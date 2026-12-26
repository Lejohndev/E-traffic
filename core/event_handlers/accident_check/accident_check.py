"""
Module xử lý phát hiện tai nạn giao thông (Accident Detection Module).
Thuộc thư mục: core/event_handlers/accident_check/accident_check.py

Tuân thủ kiến trúc Event-Driven & Kỹ năng e-Traffic Developer (skill/Instructions.md):
- Trọng số chuẩn: D:\\ĐỒ ÁN TỐT NGHIỆP\\Core\\models\\weights\\Accident.pt (RF-DETR / YOLO).
- Kết hợp Tầng Base Stream (VehicleDetector + ByteTrack VehicleTracker) và Tầng Trigger Heuristics:
  + Theo dõi quỹ đạo và vận tốc thực tế của từng phương tiện.
  + Loại bỏ triệt để hiện tượng nhận nhầm các xe đang lưu thông bình thường (False Positive khi 2 xe chạy lướt qua nhau trên góc nhìn 2D).
  + Chỉ xác nhận tai nạn khi phương tiện có va chạm/giảm tốc đột ngột (dừng bất thường sau di chuyển) và vùng tai nạn neo cố định tại hiện trường (Spatial-Temporal Anchor Confirmation).
- Lọc không gian theo khung ROI (ROI Spatial Filter): Chỉ phát hiện tai nạn nằm trong các khung xác định trên khung hình.
- Hiển thị tối giản theo yêu cầu: Trên các khung xác định trên khung hình CHỈ hiển thị phần trăm xác suất của tai nạn (ví dụ: 90.7%).
"""

import argparse
from collections import deque
import math
import os
import sys
import time
from typing import Any, Dict, List, Optional, Tuple, Union

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from torchvision.ops import nms

# Đảm bảo đường dẫn import từ thư mục gốc Core
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
CORE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(CURRENT_DIR)))
if CORE_DIR not in sys.path:
    sys.path.insert(0, CORE_DIR)
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from utils.config import (
    ACCIDENT_MODEL_DEFAULT,
    ACCIDENT_MODEL_V11X,
    ACCIDENT_MODEL_V11M,
    ACCIDENT_MODEL_V11S,
    DEFAULT_ACCIDENT_CONF,
    DEFAULT_ROI_NORMALIZED,
    ROI_CONFIG_FILE,
    SAMPLE_VIDEO_ACCIDENT,
)
from utils.video_stream import (
    VideoStream,
    VideoWriterHelper,
    resolve_video_source,
    is_live_stream,
)
from utils.visualizer import Visualizer
from utils.roi_selector import select_roi_interactive, load_roi_from_file


def compute_box_iou(b1: List[float], b2: List[float]) -> float:
    """Tính chỉ số giao trên hợp (IoU) giữa 2 bounding box [x1, y1, x2, y2]."""
    ix1, iy1 = max(b1[0], b2[0]), max(b1[1], b2[1])
    ix2, iy2 = min(b1[2], b2[2]), min(b1[3], b2[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0.0:
        return 0.0
    a1 = max(1.0, (b1[2] - b1[0]) * (b1[3] - b1[1]))
    a2 = max(1.0, (b2[2] - b2[0]) * (b2[3] - b2[1]))
    return inter / (a1 + a2 - inter)


# =====================================================================
# KIẾN TRÚC NỘI TẠI RF-DETR (DINOv2 + Deformable DETR) CHO ACCIDENT.PT
# =====================================================================

class _LayerNorm2d(nn.Module):
    def __init__(self, num_channels: int, eps: float = 1e-6):
        super().__init__()
        self.weight = nn.Parameter(torch.ones(num_channels))
        self.bias = nn.Parameter(torch.zeros(num_channels))
        self.eps = eps

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        u = x.mean(1, keepdim=True)
        s = (x - u).pow(2).mean(1, keepdim=True)
        x = (x - u) / torch.sqrt(s + self.eps)
        return self.weight[:, None, None] * x + self.bias[:, None, None]


class _ConvNormAct(nn.Module):
    def __init__(self, c1: int, c2: int, k: int = 1, s: int = 1, p: int = 0):
        super().__init__()
        self.conv = nn.Conv2d(c1, c2, k, s, p, bias=False)
        self.bn = _LayerNorm2d(c2)
        self.act = nn.SiLU(inplace=True)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.act(self.bn(self.conv(x)))


class _Bottleneck(nn.Module):
    def __init__(self, c1: int, c2: int, shortcut: bool = False, e: float = 1.0):
        super().__init__()
        c_ = int(c2 * e)
        self.cv1 = _ConvNormAct(c1, c_, 3, 1, 1)
        self.cv2 = _ConvNormAct(c_, c2, 3, 1, 1)
        self.add = shortcut and c1 == c2

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return x + self.cv2(self.cv1(x)) if self.add else self.cv2(self.cv1(x))


class _C2f(nn.Module):
    def __init__(self, c1: int, c2: int, n: int = 3, shortcut: bool = False, e: float = 0.5):
        super().__init__()
        self.c = int(c2 * e)
        self.cv1 = _ConvNormAct(c1, 2 * self.c, 1, 1, 0)
        self.cv2 = _ConvNormAct((2 + n) * self.c, c2, 1, 1, 0)
        self.m = nn.ModuleList(_Bottleneck(self.c, self.c, shortcut, e=1.0) for _ in range(n))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        y = list(self.cv1(x).chunk(2, 1))
        y.extend(m(y[-1]) for m in self.m)
        return self.cv2(torch.cat(y, 1))


class _Dinov2Embeddings(nn.Module):
    def __init__(self, hidden_size: int = 384, patch_size: int = 16, num_patches: int = 1024):
        super().__init__()
        self.cls_token = nn.Parameter(torch.zeros(1, 1, hidden_size))
        self.mask_token = nn.Parameter(torch.zeros(1, hidden_size))
        self.position_embeddings = nn.Parameter(torch.zeros(1, num_patches + 1, hidden_size))
        self.patch_embeddings = nn.Module()
        self.patch_embeddings.projection = nn.Conv2d(3, hidden_size, kernel_size=patch_size, stride=patch_size)
        self.patch_size = patch_size
        self._pos_cache_key: Optional[Tuple[int, int, torch.device, torch.dtype]] = None
        self._pos_cache_val: Optional[torch.Tensor] = None

    def interpolate_pos_encoding(self, embeddings: torch.Tensor, height: int, width: int) -> torch.Tensor:
        num_patches = embeddings.shape[1] - 1
        num_positions = self.position_embeddings.shape[1] - 1
        if num_patches == num_positions and height == width:
            return self.position_embeddings
        cache_key = (height, width, embeddings.device, embeddings.dtype)
        if self._pos_cache_key == cache_key and self._pos_cache_val is not None:
            return self._pos_cache_val
        class_pos_embed = self.position_embeddings[:, :1]
        patch_pos_embed = self.position_embeddings[:, 1:]
        dim = embeddings.shape[-1]
        h0 = height // self.patch_size
        w0 = width // self.patch_size
        sqrt_num_positions = int(math.sqrt(num_positions))
        patch_pos_embed = patch_pos_embed.reshape(1, sqrt_num_positions, sqrt_num_positions, dim).permute(0, 3, 1, 2)
        patch_pos_embed = F.interpolate(
            patch_pos_embed.float(), size=(h0, w0), mode="bicubic", align_corners=False, antialias=False
        ).to(dtype=embeddings.dtype)
        patch_pos_embed = patch_pos_embed.permute(0, 2, 3, 1).view(1, -1, dim)
        pos_enc = torch.cat((class_pos_embed.to(dtype=embeddings.dtype), patch_pos_embed), dim=1)
        self._pos_cache_key = cache_key
        self._pos_cache_val = pos_enc
        return pos_enc

    def forward(self, pixel_values: torch.Tensor) -> torch.Tensor:
        B, C, H, W = pixel_values.shape
        x = self.patch_embeddings.projection(pixel_values).flatten(2).transpose(1, 2)
        cls_tokens = self.cls_token.expand(B, -1, -1)
        x = torch.cat((cls_tokens, x), dim=1)
        return x + self.interpolate_pos_encoding(x, H, W)


class _Dinov2SelfAttention(nn.Module):
    def __init__(self, hidden_size: int = 384, num_heads: int = 6):
        super().__init__()
        self.num_heads = num_heads
        self.head_dim = hidden_size // num_heads
        self.query = nn.Linear(hidden_size, hidden_size)
        self.key = nn.Linear(hidden_size, hidden_size)
        self.value = nn.Linear(hidden_size, hidden_size)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        B, N, C = x.shape
        q = self.query(x).reshape(B, N, self.num_heads, self.head_dim).permute(0, 2, 1, 3)
        k = self.key(x).reshape(B, N, self.num_heads, self.head_dim).permute(0, 2, 1, 3)
        v = self.value(x).reshape(B, N, self.num_heads, self.head_dim).permute(0, 2, 1, 3)
        out = F.scaled_dot_product_attention(q, k, v)
        return out.transpose(1, 2).reshape(B, N, C)


class _Dinov2Attention(nn.Module):
    def __init__(self, hidden_size: int = 384, num_heads: int = 6):
        super().__init__()
        self.attention = _Dinov2SelfAttention(hidden_size, num_heads)
        self.output = nn.Module()
        self.output.dense = nn.Linear(hidden_size, hidden_size)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.output.dense(self.attention(x))


class _Dinov2LayerScale(nn.Module):
    def __init__(self, hidden_size: int = 384):
        super().__init__()
        self.lambda1 = nn.Parameter(torch.ones(hidden_size))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return x * self.lambda1


class _Dinov2MLP(nn.Module):
    def __init__(self, hidden_size: int = 384, mlp_ratio: int = 4):
        super().__init__()
        self.fc1 = nn.Linear(hidden_size, hidden_size * mlp_ratio)
        self.fc2 = nn.Linear(hidden_size * mlp_ratio, hidden_size)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.fc2(F.gelu(self.fc1(x)))


class _Dinov2Layer(nn.Module):
    def __init__(self, hidden_size: int = 384, num_heads: int = 6):
        super().__init__()
        self.norm1 = nn.LayerNorm(hidden_size, eps=1e-6)
        self.attention = _Dinov2Attention(hidden_size, num_heads)
        self.layer_scale1 = _Dinov2LayerScale(hidden_size)
        self.norm2 = nn.LayerNorm(hidden_size, eps=1e-6)
        self.mlp = _Dinov2MLP(hidden_size)
        self.layer_scale2 = _Dinov2LayerScale(hidden_size)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = x + self.layer_scale1(self.attention(self.norm1(x)))
        x = x + self.layer_scale2(self.mlp(self.norm2(x)))
        return x


class _MLP(nn.Module):
    def __init__(self, input_dim: int, hidden_dim: int, output_dim: int, num_layers: int):
        super().__init__()
        self.num_layers = num_layers
        h = [hidden_dim] * (num_layers - 1)
        self.layers = nn.ModuleList(nn.Linear(n, k) for n, k in zip([input_dim] + h, h + [output_dim]))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        for i, layer in enumerate(self.layers):
            x = F.relu(layer(x)) if i < self.num_layers - 1 else layer(x)
        return x


class _MSDeformAttn(nn.Module):
    def __init__(self, d_model: int = 256, n_levels: int = 1, n_heads: int = 16, n_points: int = 2):
        super().__init__()
        self.d_model = d_model
        self.n_levels = n_levels
        self.n_heads = n_heads
        self.n_points = n_points
        self.sampling_offsets = nn.Linear(d_model, n_heads * n_levels * n_points * 2)
        self.attention_weights = nn.Linear(d_model, n_heads * n_levels * n_points)
        self.value_proj = nn.Linear(d_model, d_model)
        self.output_proj = nn.Linear(d_model, d_model)

    def forward(self, query: torch.Tensor, reference_points: torch.Tensor, input_flatten: torch.Tensor, spatial_shapes: List[Tuple[int, int]]) -> torch.Tensor:
        B, Len_q, _ = query.shape
        B, Len_in, _ = input_flatten.shape
        H, W = spatial_shapes[0]
        value = self.value_proj(input_flatten).view(B, Len_in, self.n_heads, self.d_model // self.n_heads)
        sampling_offsets = self.sampling_offsets(query).view(B, Len_q, self.n_heads, self.n_levels, self.n_points, 2)
        attention_weights = self.attention_weights(query).view(B, Len_q, self.n_heads, self.n_levels * self.n_points)
        attention_weights = F.softmax(attention_weights, -1).view(B, Len_q, self.n_heads, self.n_levels, self.n_points)

        sampling_locations = (
            reference_points[:, :, None, :, None, :2]
            + sampling_offsets / self.n_points * reference_points[:, :, None, :, None, 2:] * 0.5
        )

        val_grid = value.permute(0, 2, 3, 1).reshape(B * self.n_heads, self.d_model // self.n_heads, H, W)
        grid = sampling_locations[:, :, :, 0, :, :] * 2.0 - 1.0
        grid = grid.permute(0, 2, 1, 3, 4).reshape(B * self.n_heads, Len_q, self.n_points, 2)
        sampled = F.grid_sample(val_grid, grid, mode="bilinear", padding_mode="zeros", align_corners=False)
        attn = attention_weights[:, :, :, 0, :].permute(0, 2, 1, 3).reshape(B * self.n_heads, 1, Len_q, self.n_points)
        out = (sampled * attn).sum(-1).view(B, self.d_model, Len_q).transpose(1, 2)
        return self.output_proj(out)


class _DecoderLayer(nn.Module):
    def __init__(self, d_model: int = 256, sa_heads: int = 8, ca_heads: int = 16, ca_points: int = 2, d_ffn: int = 2048):
        super().__init__()
        self.self_attn = nn.MultiheadAttention(d_model, sa_heads, dropout=0.0, batch_first=True)
        self.norm1 = nn.LayerNorm(d_model)
        self.cross_attn = _MSDeformAttn(d_model, 1, ca_heads, ca_points)
        self.norm2 = nn.LayerNorm(d_model)
        self.linear1 = nn.Linear(d_model, d_ffn)
        self.linear2 = nn.Linear(d_ffn, d_model)
        self.norm3 = nn.LayerNorm(d_model)

    def forward(self, tgt: torch.Tensor, query_pos: torch.Tensor, reference_points: torch.Tensor, src: torch.Tensor, spatial_shapes: List[Tuple[int, int]]) -> torch.Tensor:
        q = k = tgt + query_pos
        tgt2, _ = self.self_attn(q, k, tgt, need_weights=False)
        tgt = self.norm1(tgt + tgt2)
        tgt2 = self.cross_attn(tgt + query_pos, reference_points, src, spatial_shapes)
        tgt = self.norm2(tgt + tgt2)
        tgt2 = self.linear2(F.relu(self.linear1(tgt)))
        tgt = self.norm3(tgt + tgt2)
        return tgt


def _gen_sineembed_for_position(pos_tensor: torch.Tensor, d_model: int = 256) -> torch.Tensor:
    scale = 2 * math.pi
    dim_t = torch.arange(d_model // 2, dtype=pos_tensor.dtype, device=pos_tensor.device)
    dim_t = 10000 ** (2 * (dim_t // 2) / (d_model // 2))
    x_embed = pos_tensor[:, :, 0] * scale
    y_embed = pos_tensor[:, :, 1] * scale
    pos_x = x_embed[:, :, None] / dim_t
    pos_y = y_embed[:, :, None] / dim_t
    pos_x = torch.stack((pos_x[:, :, 0::2].sin(), pos_x[:, :, 1::2].cos()), dim=3).flatten(2)
    pos_y = torch.stack((pos_y[:, :, 0::2].sin(), pos_y[:, :, 1::2].cos()), dim=3).flatten(2)
    w_embed = pos_tensor[:, :, 2] * scale
    pos_w = w_embed[:, :, None] / dim_t
    pos_w = torch.stack((pos_w[:, :, 0::2].sin(), pos_w[:, :, 1::2].cos()), dim=3).flatten(2)
    h_embed = pos_tensor[:, :, 3] * scale
    pos_h = h_embed[:, :, None] / dim_t
    pos_h = torch.stack((pos_h[:, :, 0::2].sin(), pos_h[:, :, 1::2].cos()), dim=3).flatten(2)
    return torch.cat((pos_y, pos_x, pos_w, pos_h), dim=2)


class RFDETRAccidentNet(nn.Module):
    """Mô hình RF-DETR nội tại tương thích 100% với trọng số Accident.pt."""

    def __init__(self, num_classes: int = 3, num_queries: int = 300, group_detr: int = 13):
        super().__init__()
        self.num_queries = num_queries
        self.backbone = nn.ModuleList([nn.Module()])
        self.backbone[0].encoder = nn.Module()
        self.backbone[0].encoder.encoder = nn.Module()
        self.backbone[0].encoder.encoder.embeddings = _Dinov2Embeddings(384, 16, 1024)
        self.backbone[0].encoder.encoder.encoder = nn.Module()
        self.backbone[0].encoder.encoder.encoder.layer = nn.ModuleList([_Dinov2Layer(384, 6) for _ in range(12)])
        self.backbone[0].encoder.encoder.layernorm = nn.LayerNorm(384, eps=1e-6)

        self.backbone[0].projector = nn.Module()
        self.backbone[0].projector.stages = nn.ModuleList([
            nn.Sequential(
                _C2f(384 * 4, 256, n=3, shortcut=False, e=0.5),
                _LayerNorm2d(256, eps=1e-6),
            )
        ])

        self.transformer = nn.Module()
        self.transformer.decoder = nn.Module()
        self.transformer.decoder.layers = nn.ModuleList([_DecoderLayer(256, 8, 16, 2, 2048) for _ in range(3)])
        self.transformer.decoder.norm = nn.LayerNorm(256)
        self.transformer.decoder.ref_point_head = _MLP(512, 256, 256, 2)

        self.transformer.enc_output = nn.ModuleList([nn.Linear(256, 256) for _ in range(group_detr)])
        self.transformer.enc_output_norm = nn.ModuleList([nn.LayerNorm(256) for _ in range(group_detr)])
        self.transformer.enc_out_class_embed = nn.ModuleList([nn.Linear(256, num_classes) for _ in range(group_detr)])
        self.transformer.enc_out_bbox_embed = nn.ModuleList([_MLP(256, 256, 4, 3) for _ in range(group_detr)])

        self.class_embed = nn.Linear(256, num_classes)
        self.bbox_embed = _MLP(256, 256, 4, 3)
        self.refpoint_embed = nn.Embedding(num_queries * group_detr, 4)
        self.query_feat = nn.Embedding(num_queries * group_detr, 256)
        self._proposals_cache_key: Optional[Tuple[int, int, torch.device, torch.dtype]] = None
        self._proposals_cache_val: Optional[torch.Tensor] = None

    def forward(self, pixel_values: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        B, C, H, W = pixel_values.shape
        h_p, w_p = H // 16, W // 16
        x = self.backbone[0].encoder.encoder.embeddings(pixel_values)
        feats = []
        for idx, layer in enumerate(self.backbone[0].encoder.encoder.encoder.layer):
            x = layer(x)
            if idx in [2, 5, 8, 11]:
                out_x = self.backbone[0].encoder.encoder.layernorm(x) if idx == 11 else x
                feats.append(out_x[:, 1:, :].transpose(1, 2).reshape(B, 384, h_p, w_p))

        cat_feats = torch.cat(feats, dim=1)
        proj = self.backbone[0].projector.stages[0](cat_feats)
        src = proj.flatten(2).transpose(1, 2)

        prop_key = (h_p, w_p, src.device, src.dtype)
        if self._proposals_cache_key == prop_key and self._proposals_cache_val is not None:
            proposals = self._proposals_cache_val.expand(B, -1, -1)
        else:
            grid_y, grid_x = torch.meshgrid(
                torch.linspace(0.5 / h_p, 1.0 - 0.5 / h_p, h_p, dtype=src.dtype, device=src.device),
                torch.linspace(0.5 / w_p, 1.0 - 0.5 / w_p, w_p, dtype=src.dtype, device=src.device),
                indexing="ij",
            )
            grid_xy = torch.stack([grid_x, grid_y], dim=-1).view(1, -1, 2)
            wh = torch.full_like(grid_xy, 0.05)
            base_proposals = torch.cat([grid_xy, wh], dim=-1)
            self._proposals_cache_key = prop_key
            self._proposals_cache_val = base_proposals
            proposals = base_proposals.expand(B, -1, -1)

        enc_mem = self.transformer.enc_output_norm[0](self.transformer.enc_output[0](src))
        enc_logits = self.transformer.enc_out_class_embed[0](enc_mem)
        enc_delta = self.transformer.enc_out_bbox_embed[0](enc_mem)
        enc_cxcy = enc_delta[..., :2] * proposals[..., 2:] + proposals[..., :2]
        enc_wh = enc_delta[..., 2:].exp() * proposals[..., 2:]
        enc_boxes = torch.cat([enc_cxcy, enc_wh], dim=-1)

        _, topk_idx = torch.topk(enc_logits.max(-1).values, self.num_queries, dim=1)
        enc_ref = torch.gather(enc_boxes, 1, topk_idx.unsqueeze(-1).expand(-1, -1, 4))
        ref_emb = self.refpoint_embed.weight[:self.num_queries].unsqueeze(0)
        ref_cxcy = ref_emb[..., :2] * enc_ref[..., 2:] + enc_ref[..., :2]
        ref_wh = ref_emb[..., 2:].exp() * enc_ref[..., 2:]
        ref_points = torch.cat([ref_cxcy, ref_wh], dim=-1)

        tgt = self.query_feat.weight[:self.num_queries].unsqueeze(0).expand(B, -1, -1)
        query_sine = _gen_sineembed_for_position(ref_points, 256)
        query_pos = self.transformer.decoder.ref_point_head(query_sine)
        spatial_shapes = [(h_p, w_p)]

        for layer in self.transformer.decoder.layers:
            tgt = layer(tgt, query_pos, ref_points.unsqueeze(2), src, spatial_shapes)

        out_norm = self.transformer.decoder.norm(tgt)
        logits = self.class_embed(out_norm)
        d_boxes = self.bbox_embed(out_norm)
        pred_cxcy = d_boxes[..., :2] * ref_points[..., 2:] + ref_points[..., :2]
        pred_wh = d_boxes[..., 2:].exp() * ref_points[..., 2:]
        pred_boxes = torch.cat([pred_cxcy, pred_wh], dim=-1)
        return logits, pred_boxes


# =====================================================================
# BỘ PHÁT HIỆN TAI NẠN TRÊN CÁC KHUNG XÁC ĐỊNH (ACCIDENT DETECTOR)
# =====================================================================

class AccidentDetector:
    """
    Bộ phát hiện tai nạn giao thông trên các khung xác định (Multi-Zone ROI).
    Sử dụng model chuẩn: D:\\ĐỒ ÁN TỐT NGHIỆP\\Core\\models\\weights\\Accident.pt
    Tích hợp màng lọc Động học & Không gian - Thời gian (Kinematic & Spatial-Temporal Filter)
    từ tầng Tracking (ByteTrack) để loại bỏ hoàn toàn nhận nhầm xe đang chạy.
    """

    def __init__(
        self,
        model_path: Optional[str] = None,
        conf_threshold: float = 0.50,
        iou_threshold: float = 0.40,
        roi_zones: Optional[List[Dict[str, Any]]] = None,
        device: Optional[str] = None,
        min_confirm_frames: int = 4,
        cooldown_frames: int = 60,
        input_resolution: int = 560,
        use_kinematic_filter: bool = True,
    ):
        self.model_path = self._resolve_model_path(model_path)
        self.conf_threshold = conf_threshold
        self.iou_threshold = iou_threshold
        self.min_confirm_frames = max(1, min_confirm_frames)
        self.cooldown_frames = max(10, cooldown_frames)
        self.input_resolution = input_resolution
        self.roi_zones: List[Dict[str, Any]] = roi_zones or []
        self.use_kinematic_filter = use_kinematic_filter

        if device is None:
            self.device = "cuda" if torch.cuda.is_available() else "cpu"
        else:
            self.device = device
        self.use_half = str(self.device).startswith("cuda")

        print(f"[AccidentDetector] Đang nạp mô hình tai nạn từ: {self.model_path} trên thiết bị: {self.device} (FP16={self.use_half})")
        self.backend_type = "rfdetr"
        self.model: Any = None
        self.names: Dict[int, str] = {}
        self.accident_class_ids: List[int] = [1]
        self._load_model()

        # Chuẩn hóa ảnh cho RF-DETR
        self._mean = torch.tensor([0.485, 0.456, 0.406], device=self.device).view(1, 3, 1, 1)
        self._std = torch.tensor([0.229, 0.224, 0.225], device=self.device).view(1, 3, 1, 1)

        # Bộ theo dõi động học phương tiện nội bộ (nếu người gọi không truyền active_vehicles từ ngoài vào)
        self._internal_veh_detector = None
        self._internal_veh_tracker = None

        # Lưu lịch sử vận tốc cửa sổ trượt (chống sai số phối cảnh xa) của từng Track ID, vị trí va chạm bị khuất và điểm neo tai nạn
        self.vehicle_max_speeds: Dict[int, float] = {}
        self.vehicle_recent_speeds: Dict[int, deque] = {}
        self.recent_vru_boxes: List[Dict[str, Any]] = []
        self.recent_crash_boxes: List[Dict[str, Any]] = []
        self.accident_spots: List[Dict[str, Any]] = []

        # Trạng thái màng lọc xác thực thời gian (Temporal Confirmation Filter)
        self.consecutive_accident_frames = 0
        self.is_confirmed_accident = False
        self.sos_cooldown_counter = 0
        self.total_accident_frames = 0
        self.last_confirmed_frame = -1

    def _resolve_model_path(self, user_path: Optional[str] = None) -> str:
        if user_path and os.path.exists(user_path) and os.path.getsize(user_path) > 1000:
            return user_path

        candidates = [
            ACCIDENT_MODEL_DEFAULT,
            ACCIDENT_MODEL_V11X,
            ACCIDENT_MODEL_V11M,
            ACCIDENT_MODEL_V11S,
        ]
        for path in candidates:
            if path and os.path.exists(path) and os.path.getsize(path) > 1000:
                return path

        raise FileNotFoundError(
            f"Không tìm thấy trọng số mô hình tai nạn tại: {ACCIDENT_MODEL_DEFAULT}"
        )

    def _load_model(self) -> None:
        """Tự động nhận diện và nạp checkpoint RF-DETR (Accident.pt) hoặc Ultralytics YOLO."""
        ckpt = torch.load(self.model_path, map_location="cpu", weights_only=False)
        if isinstance(ckpt, dict) and "model" in ckpt and isinstance(ckpt["model"], dict) and "class_embed.weight" in ckpt["model"]:
            self.backend_type = "rfdetr"
            sd = ckpt["model"]
            num_classes = sd["class_embed.weight"].shape[0]
            group_detr = sum(1 for k in sd if k.startswith("transformer.enc_output.") and k.endswith(".weight"))
            num_queries = sd["query_feat.weight"].shape[0] // max(1, group_detr)
            net = RFDETRAccidentNet(num_classes=num_classes, num_queries=num_queries, group_detr=group_detr)
            net.load_state_dict(sd, strict=True)
            self.model = net.to(self.device).eval()
            self.names = {1: "accident", 2: "normal_traffic"}
            self.accident_class_ids = [1]
            print(f"[AccidentDetector] Đã nạp thành công kiến trúc RF-DETR ({num_queries} queries, {num_classes} classes).")
        else:
            from ultralytics import YOLO
            self.backend_type = "yolo"
            self.model = YOLO(self.model_path)
            self.names = self.model.names
            self.accident_class_ids = [
                cid for cid, name in self.names.items() if "accident" in str(name).lower()
            ] or [0]
            print(f"[AccidentDetector] Đã nạp thành công kiến trúc YOLO: {self.names}")

    def _ensure_internal_tracker(self) -> None:
        """Khởi tạo tầng Base Stream (VehicleDetector + VehicleTracker) khi cần lọc xe đang chạy."""
        if self._internal_veh_detector is None or self._internal_veh_tracker is None:
            from core.detection.vehicle_detect import VehicleDetector
            from core.detection.tracker import VehicleTracker
            self._internal_veh_detector = VehicleDetector(conf_threshold=0.20, device=self.device)
            self._internal_veh_detector.imgsz = 640
            self._internal_veh_tracker = VehicleTracker(history_length=30, only_roi=False, confirm_time=0.3)

    def set_roi_zones(self, roi_zones: List[Dict[str, Any]]) -> None:
        """Cập nhật danh sách các khung vùng xác định (Multi-Zone ROI)."""
        self.roi_zones = roi_zones or []

    def is_box_in_roi(self, bbox: List[float], roi_zones: Optional[List[Dict[str, Any]]] = None) -> Tuple[bool, Optional[str]]:
        """
        Kiểm tra khung phát hiện tai nạn có nằm trong các khung xác định (ROI Zones) trên khung hình hay không.
        """
        zones = roi_zones if roi_zones is not None else self.roi_zones
        if not zones:
            return True, None

        x1, y1, x2, y2 = bbox
        cx = (x1 + x2) / 2.0
        cy = (y1 + y2) / 2.0
        bw = x2 - x1
        bh = y2 - y1

        check_points = [
            (cx, cy),
            (cx, y2),
            (cx, y1 + 0.75 * bh),
            (x1 + 0.20 * bw, y2),
            (x2 - 0.20 * bw, y2),
            (x1 + 0.20 * bw, cy),
            (x2 - 0.20 * bw, cy),
        ]

        for z in zones:
            poly = z.get("points")
            if poly is None or len(poly) < 3:
                continue
            poly_np = np.array(poly, dtype=np.int32)

            for pt in check_points:
                if cv2.pointPolygonTest(poly_np, (float(pt[0]), float(pt[1])), False) >= 0:
                    return True, z.get("name", z.get("id", "zone"))

            for vertex in poly_np:
                vx, vy = float(vertex[0]), float(vertex[1])
                if x1 <= vx <= x2 and y1 <= vy <= y2:
                    return True, z.get("name", z.get("id", "zone"))

        return False, None

    def reset_state(self) -> None:
        """Đặt lại trạng thái bộ lọc thời gian và điểm neo tai nạn."""
        self.consecutive_accident_frames = 0
        self.is_confirmed_accident = False
        self.sos_cooldown_counter = 0
        self.total_accident_frames = 0
        self.last_confirmed_frame = -1
        self.vehicle_max_speeds.clear()
        self.vehicle_recent_speeds.clear()
        self.recent_vru_boxes.clear()
        self.recent_crash_boxes.clear()
        self.accident_spots.clear()

    def _infer_raw(self, frame: np.ndarray, conf_thresh: float) -> List[Dict[str, Any]]:
        """Chạy suy luận trên frame và trả về danh sách các ứng viên tai nạn đã qua NMS."""
        h, w = frame.shape[:2]
        raw_boxes = []
        raw_scores = []
        raw_classes = []

        if self.backend_type == "rfdetr":
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            resized = cv2.resize(rgb, (self.input_resolution, self.input_resolution), interpolation=cv2.INTER_LINEAR)
            inp = torch.from_numpy(resized).to(device=self.device, non_blocking=True)
            inp = inp.permute(2, 0, 1).float().unsqueeze(0).div_(255.0)
            inp = (inp - self._mean) / self._std

            with torch.inference_mode(), torch.amp.autocast("cuda", dtype=torch.float16, enabled=self.use_half):
                logits, pred_boxes = self.model(inp)

            with torch.inference_mode():
                probs = logits.float().sigmoid()[0]       # [300, 3]
                boxes_cxcywh = pred_boxes.float()[0]      # [300, 4]

                acc_probs = probs[:, self.accident_class_ids]
                max_scores, cls_offsets = acc_probs.max(dim=-1)
                keep = max_scores >= conf_thresh

                if keep.any():
                    sel_scores = max_scores[keep]
                    sel_boxes = boxes_cxcywh[keep]
                    sel_cls = [self.accident_class_ids[int(i)] for i in cls_offsets[keep]]

                    cx = sel_boxes[:, 0] * w
                    cy = sel_boxes[:, 1] * h
                    bw = sel_boxes[:, 2] * w
                    bh = sel_boxes[:, 3] * h

                    x1 = torch.clamp(cx - bw * 0.5, 0, w)
                    y1 = torch.clamp(cy - bh * 0.5, 0, h)
                    x2 = torch.clamp(cx + bw * 0.5, 0, w)
                    y2 = torch.clamp(cy + bh * 0.5, 0, h)
                    xyxy_tensor = torch.stack([x1, y1, x2, y2], dim=-1)

                    keep_nms = nms(xyxy_tensor, sel_scores, self.iou_threshold)
                    for idx in keep_nms:
                        b_list = [round(float(v), 2) for v in xyxy_tensor[idx].cpu().tolist()]
                        bw_px = b_list[2] - b_list[0]
                        bh_px = b_list[3] - b_list[1]
                        if bw_px < w * 0.04 or bh_px < h * 0.04:
                            continue
                        if bw_px > w * 0.92 and bh_px > h * 0.92:
                            continue
                        raw_boxes.append(b_list)
                        raw_scores.append(round(float(sel_scores[idx].cpu()), 4))
                        raw_classes.append(sel_cls[int(idx)])
        else:
            results = self.model(
                frame,
                conf=conf_thresh,
                iou=self.iou_threshold,
                device=self.device,
                half=self.use_half,
                verbose=False,
            )
            result = results[0]
            if result.boxes is not None and len(result.boxes) > 0:
                for box in result.boxes:
                    cls_id = int(box.cls[0].cpu().numpy())
                    if cls_id not in self.accident_class_ids:
                        continue
                    xyxy = [round(float(v), 2) for v in box.xyxy[0].cpu().numpy().tolist()]
                    score = round(float(box.conf[0].cpu().numpy()), 4)
                    raw_boxes.append(xyxy)
                    raw_scores.append(score)
                    raw_classes.append(cls_id)

        detections = []
        for bbox, score, cid in zip(raw_boxes, raw_scores, raw_classes):
            detections.append({
                "bbox": bbox,
                "confidence": score,
                "percentage": round(score * 100.0, 1),
                "class_id": cid,
                "class_name": "accident",
            })
        return detections

    def filter_moving_vehicles(
        self,
        candidates: List[Dict[str, Any]],
        active_vehicles: List[Any],
        frame_shape: Optional[Tuple[int, ...]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Màng lọc Động học & Không gian - Thời gian (Kinematic & Spatial-Temporal Heuristics):
        Loại bỏ hoàn toàn các phương tiện đang chạy bình thường bị nhận nhầm là tai nạn:
        1. Cập nhật vận tốc cực đại lịch sử của từng phương tiện từ ByteTrack.
        2. Chuẩn hóa ngưỡng vận tốc và quãng đường theo độ phân giải khung hình (`scale = max(w, h) / 1000.0`).
        3. Với mỗi vùng nghi vấn tai nạn (candidate box):
           - Chỉ ghi nhận vùng ứng viên khi bên trong có phương tiện đã từng lưu thông với vận tốc đáng kể (`max_spd >= 7.5 * scale`) và bị giảm tốc đột ngột sau va chạm (`spd <= 2.6 * scale` và `spd <= 0.30 * max_spd`, quãng đường `>= 25.0 * scale`), hoặc có từ 2 phương tiện tốc độ cao va chạm nhau và giảm tốc.
           - Các xe đơn lẻ đang chạy bình thường hoặc chỉ dừng chờ đèn đỏ đều bị loại bỏ.
           - Vùng tai nạn phải neo cố định tại cùng vị trí không gian (`IoU >= 0.40`) tối thiểu `min_confirm_frames` liên tiếp mới chính thức xác nhận.
        """
        if frame_shape is not None and len(frame_shape) >= 2:
            scale = max(float(frame_shape[0]), float(frame_shape[1])) / 1000.0
        else:
            scale = 1.92

        for v in active_vehicles:
            tid = getattr(v, "track_id", v.get("track_id", -1))
            hits = getattr(v, "hits", v.get("hits", 0))
            spd = float(getattr(v, "speed_px", v.get("speed_px", 0.0)))
            dist = float(getattr(v, "distance_travelled", v.get("distance_travelled", 0.0)))
            cls_name = str(getattr(v, "class_name", v.get("class_name", ""))).lower()
            vb = getattr(v, "bbox", v.get("bbox", [0, 0, 0, 0]))
            cx, cy = getattr(v, "centroid", v.get("centroid", (0.0, 0.0)))
            if tid >= 0 and hits >= 3:
                if tid not in self.vehicle_recent_speeds:
                    self.vehicle_recent_speeds[tid] = deque(maxlen=40)
                self.vehicle_recent_speeds[tid].append(spd)
                recent_max = max(self.vehicle_recent_speeds[tid])
                self.vehicle_max_speeds[tid] = recent_max
                if cls_name in ("bicycle", "motorcycle", "person") and recent_max >= 2.0 * scale and dist >= 12.0 * scale:
                    self.recent_vru_boxes.append({"bbox": vb, "centroid": (cx, cy), "age": 0})
                if recent_max >= 7.5 * scale and dist >= 25.0 * scale and spd <= 5.0 * scale and spd <= 0.32 * recent_max:
                    self.recent_crash_boxes.append({"bbox": vb, "centroid": (cx, cy), "age": 0})

        for rv in self.recent_vru_boxes:
            rv["age"] += 1
        self.recent_vru_boxes = [rv for rv in self.recent_vru_boxes if rv["age"] <= 45]

        for rc in self.recent_crash_boxes:
            rc["age"] += 1
        self.recent_crash_boxes = [rc for rc in self.recent_crash_boxes if rc["age"] <= 35]

        matched_spot_indices = set()
        confirmed_boxes: List[Dict[str, Any]] = []

        for cand in candidates:
            bx = cand["bbox"]
            inner_vehicles = []
            for v in active_vehicles:
                cx, cy = getattr(v, "centroid", v.get("centroid", (0.0, 0.0)))
                vb = getattr(v, "bbox", v.get("bbox", [0, 0, 0, 0]))
                if (bx[0] <= cx <= bx[2] and bx[1] <= cy <= bx[3]) or compute_box_iou(bx, vb) >= 0.20:
                    inner_vehicles.append(v)

            # Phân tích trạng thái giảm tốc đột ngột sau va chạm của các xe trong vùng nghi vấn
            crashed_stopped_vehs = []
            high_energy_vehs = []
            slow_established_vehs = []
            fallen_vru_vehs = []
            for v in inner_vehicles:
                tid = getattr(v, "track_id", v.get("track_id", -1))
                hits = int(getattr(v, "hits", v.get("hits", 0)))
                spd = float(getattr(v, "speed_px", v.get("speed_px", 0.0)))
                dist = float(getattr(v, "distance_travelled", v.get("distance_travelled", 0.0)))
                cls_name = str(getattr(v, "class_name", v.get("class_name", ""))).lower()
                max_spd = self.vehicle_max_speeds.get(tid, 0.0)

                if hits >= 3 and spd <= 3.5 * scale:
                    slow_established_vehs.append((tid, spd, max_spd))

                if max_spd >= 7.5 * scale and dist >= 20.0 * scale:
                    high_energy_vehs.append((v, tid, spd, max_spd, dist))
                    if spd <= 2.8 * scale and spd <= 0.30 * max_spd and dist >= 25.0 * scale:
                        crashed_stopped_vehs.append(v)

                if cls_name in ("bicycle", "motorcycle", "person") and max_spd >= 2.0 * scale:
                    if spd <= 1.2 * scale and spd <= 0.35 * max_spd:
                        fallen_vru_vehs.append(v)

            # Trường hợp xe 2 bánh hoặc ô tô vừa va chạm/giảm tốc mạnh rồi bị biến dạng, khói/đèn che khuất làm mất dấu YOLO tạm thời
            has_flipped_vru = False
            has_occluded_wreckage = False
            if not inner_vehicles and cand.get("confidence", 0.0) >= 0.70:
                for rv in self.recent_vru_boxes:
                    rcx, rcy = rv["centroid"]
                    if (bx[0] <= rcx <= bx[2] and bx[1] <= rcy <= bx[3]) or compute_box_iou(bx, rv["bbox"]) >= 0.20:
                        has_flipped_vru = True
                        break
                if not has_flipped_vru:
                    for rc in self.recent_crash_boxes:
                        rcx, rcy = rc["centroid"]
                        if (bx[0] <= rcx <= bx[2] and bx[1] <= rcy <= bx[3]) or compute_box_iou(bx, rc["bbox"]) >= 0.20:
                            has_occluded_wreckage = True
                            break

            # Trường hợp 2 xe tốc độ cao đâm trực diện, hoặc 1 xe tốc độ cao đâm đuôi/ngang vào xe đang chạy chậm phía trước và mất >= 65% vận tốc
            has_multi_car_impact = (
                len(high_energy_vehs) >= 2
                and any(spd <= 3.5 * scale and spd <= 0.38 * max_spd for _, _, spd, max_spd, _ in high_energy_vehs)
            )
            has_rear_end_impact = any(
                spd <= 6.0 * scale
                and spd <= 0.35 * max_spd
                and any(other_tid != he_tid for other_tid, _, _ in slow_established_vehs)
                for _, he_tid, spd, max_spd, _ in high_energy_vehs
            )
            has_crash_signature = (
                bool(crashed_stopped_vehs)
                or has_multi_car_impact
                or has_rear_end_impact
                or bool(fallen_vru_vehs)
                or has_flipped_vru
                or has_occluded_wreckage
            )

            # Đối chiếu với các điểm neo hiện trường tai nạn (Spatial Anchor Spots)
            best_spot_idx = None
            best_iou = 0.0
            for idx, spot in enumerate(self.accident_spots):
                iou = compute_box_iou(bx, spot["bbox"])
                if iou >= 0.40 and iou > best_iou:
                    best_iou = iou
                    best_spot_idx = idx

            if best_spot_idx is not None:
                spot = self.accident_spots[best_spot_idx]
                matched_spot_indices.add(best_spot_idx)
                if spot["confirmed"]:
                    spot["bbox"] = bx
                    spot["missed"] = 0
                    spot["streak"] += 1
                    confirmed_boxes.append(cand)
                else:
                    if has_crash_signature:
                        spot["bbox"] = bx
                        spot["streak"] += 1
                        spot["missed"] = 0
                        if spot["streak"] >= self.min_confirm_frames:
                            spot["confirmed"] = True
                            confirmed_boxes.append(cand)
                    else:
                        spot["streak"] = max(0, spot["streak"] - 1)
            else:
                if has_crash_signature:
                    new_spot = {
                        "bbox": bx,
                        "streak": 1,
                        "confirmed": (1 >= self.min_confirm_frames),
                        "missed": 0,
                    }
                    self.accident_spots.append(new_spot)
                    matched_spot_indices.add(len(self.accident_spots) - 1)
                    if new_spot["confirmed"]:
                        confirmed_boxes.append(cand)

        # Cập nhật và dọn dẹp các điểm neo đã hết hiệu lực
        for idx, spot in enumerate(self.accident_spots):
            if idx not in matched_spot_indices:
                spot["missed"] += 1
                if not spot["confirmed"]:
                    spot["streak"] = max(0, spot["streak"] - 1)
        self.accident_spots = [sp for sp in self.accident_spots if sp["missed"] <= 15]

        return confirmed_boxes

    def predict(
        self,
        frame: np.ndarray,
        frame_idx: int = 0,
        roi_zones: Optional[List[Dict[str, Any]]] = None,
        conf: Optional[float] = None,
        active_vehicles: Optional[List[Any]] = None,
        fps: float = 30.0,
    ) -> Dict[str, Any]:
        """
        Dự đoán tai nạn trên các khung xác định (ROI Zones) của khung hình,
        kết hợp màng lọc động học từ tầng Tracking để loại bỏ các xe đang chạy bình thường.
        """
        target_conf = conf if conf is not None else self.conf_threshold
        active_zones = roi_zones if roi_zones is not None else self.roi_zones

        # 1. Lấy danh sách phương tiện đang theo dõi từ tầng Tracking (hoặc tự động chạy bộ theo dõi nội bộ)
        if self.use_kinematic_filter and active_vehicles is None:
            self._ensure_internal_tracker()
            raw_tracked, _ = self._internal_veh_detector.track(frame, persist=True)
            active_vehicles = self._internal_veh_tracker.update(
                raw_tracked, frame_idx=frame_idx, roi_zones=None, fps=fps
            )

        # 2. Suy luận ứng viên từ model Accident.pt
        all_candidates = self._infer_raw(frame, conf_thresh=target_conf)

        # 3. Lọc theo khung vùng xác định (Multi-Zone ROI) trên khung hình
        roi_candidates: List[Dict[str, Any]] = []
        for det in all_candidates:
            in_roi, zone_name = self.is_box_in_roi(det["bbox"], active_zones)
            if in_roi:
                det["zone_name"] = zone_name
                roi_candidates.append(det)

        # 4. Áp dụng màng lọc Động học & Không gian - Thời gian để loại bỏ xe đang chạy bình thường
        if self.use_kinematic_filter and active_vehicles is not None:
            accident_boxes = self.filter_moving_vehicles(
                roi_candidates, active_vehicles, frame_shape=frame.shape[:2]
            )
        else:
            accident_boxes = roi_candidates

        max_conf = max((det["confidence"] for det in accident_boxes), default=0.0)
        is_accident_instant = len(accident_boxes) > 0
        should_trigger_sos = False

        if is_accident_instant:
            self.consecutive_accident_frames += 1
            self.total_accident_frames += 1
            self.is_confirmed_accident = True
            self.last_confirmed_frame = frame_idx
            if self.sos_cooldown_counter <= 0:
                should_trigger_sos = True
                self.sos_cooldown_counter = self.cooldown_frames
        else:
            if self.consecutive_accident_frames > 0:
                self.consecutive_accident_frames -= 1
            if self.consecutive_accident_frames == 0:
                self.is_confirmed_accident = False

        if self.sos_cooldown_counter > 0:
            self.sos_cooldown_counter -= 1

        if not is_accident_instant:
            severity = "NONE"
        elif max_conf >= 0.70 or self.consecutive_accident_frames >= 10:
            severity = "CRITICAL"
        elif max_conf >= 0.40 or self.consecutive_accident_frames >= 5:
            severity = "WARNING"
        else:
            severity = "INFO"

        return {
            "is_accident": is_accident_instant,
            "is_confirmed": self.is_confirmed_accident,
            "max_confidence": round(max_conf, 4),
            "max_percentage": round(max_conf * 100.0, 1),
            "severity": severity,
            "accident_boxes": accident_boxes,
            "all_detections": all_candidates,
            "should_trigger_sos": should_trigger_sos,
            "consecutive_hits": self.consecutive_accident_frames,
            "frame_idx": frame_idx,
        }

    def trigger_check_from_tracking(
        self,
        frame: np.ndarray,
        active_vehicles: Optional[List[Any]] = None,
        frame_idx: int = 0,
        roi_zones: Optional[List[Dict[str, Any]]] = None,
        fps: float = 30.0,
    ) -> Dict[str, Any]:
        """Kích hoạt thẩm định tai nạn từ tầng Tracking trên các khung vùng ROI xác định."""
        return self.predict(
            frame,
            frame_idx=frame_idx,
            roi_zones=roi_zones,
            active_vehicles=active_vehicles,
            fps=fps,
        )


def stream_accident_detection(
    video_source: Optional[Union[str, int]] = None,
    roi_source: Optional[Union[str, int]] = None,
    model_path: str = ACCIDENT_MODEL_DEFAULT,
    conf_threshold: float = 0.50,
    roi_file: str = ROI_CONFIG_FILE,
    use_grid: bool = True,
    draw_roi: bool = False,
    redraw_roi: bool = False,
    skip_frames: int = 0,
    max_frames: int = 0,
    threaded: bool = False,
):
    """
    Generator stream phát hiện tai nạn giao thông từ MỌI nguồn đầu vào:
    - File video cục bộ (.mp4, .avi, .mov, ...)
    - Webcam (0, "0", "webcam:0")
    - Camera IP / RTSP (rtsp://...)
    - HTTP / HTTPS / MJPEG / HLS (.m3u8)

    Yields: Dict {"frame": annotated_frame, "result": res, "frame_idx": idx, "stream": stream}
    """
    from core.detection.vehicle_detect import VehicleDetector
    from core.detection.tracker import VehicleTracker

    resolved_src = resolve_video_source(video_source, fallback=SAMPLE_VIDEO_ACCIDENT)
    roi_lookup_src = roi_source or video_source or resolved_src
    live_mode = is_live_stream(resolved_src)

    stream = VideoStream(resolved_src, reconnect=live_mode, threaded=threaded and live_mode)
    width, height = stream.width, stream.height
    fps = stream.fps

    roi_zones: List[Dict[str, Any]] = []
    if use_grid:
        if draw_roi or redraw_roi:
            roi_zones = select_roi_interactive(
                video_source=roi_lookup_src,
                save_path=roi_file,
                force_redraw=redraw_roi,
            )
        else:
            roi_zones = load_roi_from_file(
                roi_file,
                target_size=(width, height),
                video_source=roi_lookup_src,
            )

        if not roi_zones:
            roi_zones = [{
                "id": "zone_1",
                "name": "Zone 1",
                "color": (0, 255, 255),
                "points": np.array(
                    [[int(px * width), int(py * height)] for px, py in DEFAULT_ROI_NORMALIZED],
                    dtype=np.int32,
                ),
            }]

    vehicle_detector = VehicleDetector(conf_threshold=0.20)
    vehicle_detector.imgsz = 640
    vehicle_tracker = VehicleTracker(history_length=30, only_roi=False, confirm_time=0.3)

    accident_detector = AccidentDetector(
        model_path=model_path,
        conf_threshold=conf_threshold,
        roi_zones=roi_zones,
        use_kinematic_filter=True,
    )
    visualizer = Visualizer(draw_trajectory=False)

    try:
        for idx, frame in stream.iter_frames(skip_frames=skip_frames):
            raw_tracked, _ = vehicle_detector.track(frame, persist=True)
            active_vehicles = vehicle_tracker.update(
                raw_tracked, frame_idx=idx, roi_zones=None, fps=fps
            )

            res = accident_detector.trigger_check_from_tracking(
                frame=frame,
                active_vehicles=active_vehicles,
                frame_idx=idx,
                roi_zones=roi_zones,
                fps=fps,
            )
            accident_boxes = res["accident_boxes"]

            if roi_zones:
                for z in roi_zones:
                    poly = np.array(z["points"], dtype=np.int32)
                    color = z.get("color", (0, 255, 255))
                    cv2.polylines(frame, [poly], isClosed=True, color=color, thickness=2, lineType=cv2.LINE_AA)

            if accident_boxes:
                frame = visualizer.draw_accident_boxes(
                    frame=frame,
                    accident_boxes=accident_boxes,
                    show_confidence=False,
                )

            yield {
                "frame": frame,
                "result": res,
                "frame_idx": idx,
                "stream": stream,
            }

            if 0 < max_frames <= idx:
                break
    finally:
        stream.release()


def run_accident_detection(
    video_source: Optional[Union[str, int]] = None,
    model_path: str = ACCIDENT_MODEL_DEFAULT,
    conf_threshold: float = 0.50,
    output_path: Optional[str] = None,
    roi_file: str = ROI_CONFIG_FILE,
    use_grid: bool = True,
    draw_roi: bool = False,
    redraw_roi: bool = False,
    max_frames: int = 0,
    skip_frames: int = 0,
    no_save: bool = False,
    show: bool = False,
) -> Dict[str, Any]:
    """
    Chạy nhận diện tai nạn từ mọi nguồn (File, Webcam, RTSP, HTTP/HLS) kết hợp lọc động học Tracking.
    """
    resolved_src = resolve_video_source(video_source, fallback=SAMPLE_VIDEO_ACCIDENT)
    live_mode = is_live_stream(resolved_src)

    if output_path is None and not no_save:
        output_path = os.path.join(CORE_DIR, "data", "test_accident_output.mp4")

    print("=" * 70)
    print(f"[ACCIDENT CHECK] Nguồn đầu vào : {resolved_src} (Live={live_mode})")
    print(f"[ACCIDENT CHECK] Model tai nạn : {model_path}")
    print(f"[ACCIDENT CHECK] Chế độ lọc    : Event-Driven Tracking + Kinematic Heuristics")
    print("=" * 70)

    writer = None
    frame_idx = 0
    detected_frames = 0
    max_accident_pct = 0.0
    t_start = time.time()

    try:
        for item in stream_accident_detection(
            video_source=resolved_src,
            model_path=model_path,
            conf_threshold=conf_threshold,
            roi_file=roi_file,
            use_grid=use_grid,
            draw_roi=draw_roi,
            redraw_roi=redraw_roi,
            skip_frames=skip_frames,
            max_frames=max_frames,
        ):
            frame = item["frame"]
            res = item["result"]
            frame_idx = item["frame_idx"]
            stream = item["stream"]
            accident_boxes = res["accident_boxes"]

            if writer is None and not no_save and output_path:
                writer = VideoWriterHelper(
                    output_path=output_path,
                    fps=stream.fps,
                    frame_size=(stream.width, stream.height),
                )

            if res["is_accident"]:
                detected_frames += 1
                if res["max_percentage"] > max_accident_pct:
                    max_accident_pct = res["max_percentage"]

            if writer is not None:
                writer.write(frame)

            if show:
                cv2.imshow("Accident Detection", frame)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break

            if frame_idx % 20 == 0 or res["is_accident"]:
                pct_list = [f"{b['percentage']:.1f}%" for b in accident_boxes]
                pct_str = ", ".join(pct_list) if pct_list else "0% (Normal)"
                total_f = stream.total_frames if stream.total_frames > 0 else "LIVE"
                print(f"Frame [{frame_idx:03d}/{total_f}] | Tai nạn trong khung: {pct_str}")
    finally:
        if writer is not None:
            writer.release()
        if show:
            cv2.destroyAllWindows()

    elapsed = time.time() - t_start
    print("=" * 70)
    print(f"[HOÀN TẤT] Đã xử lý {frame_idx} frames trong {elapsed:.2f}s.")
    print(f"-> Số frame xác nhận tai nạn  : {detected_frames} frames")
    print(f"-> Xác suất tai nạn cao nhất  : {max_accident_pct:.1f}%")
    if not no_save and output_path:
        print(f"-> Video kết quả lưu tại      : {output_path}")
    print("=" * 70)

    return {
        "frames_processed": frame_idx,
        "detected_frames": detected_frames,
        "max_percentage": max_accident_pct,
        "output_path": None if no_save else output_path,
    }


def main():
    parser = argparse.ArgumentParser(description="Phát hiện tai nạn giao thông đa nguồn (File, Webcam, RTSP, HTTP/HLS)")
    parser.add_argument("--source", "--video", dest="source", type=str, default=None, help="Nguồn đầu vào: file video, webcam (0 / webcam:0), RTSP (rtsp://...), HTTP/HLS (http://...)")
    parser.add_argument("--model", type=str, default=ACCIDENT_MODEL_DEFAULT, help="Đường dẫn model Accident.pt")
    parser.add_argument("--conf", type=float, default=0.50, help="Ngưỡng tự tin phát hiện tai nạn (mặc định: 0.50)")
    parser.add_argument("--output", type=str, default=os.path.join(CORE_DIR, "data", "test_accident_output.mp4"), help="Đường dẫn lưu video kết quả")
    parser.add_argument("--no-save", action="store_true", help="Không ghi file video đầu ra (hữu ích cho camera live)")
    parser.add_argument("--roi-file", type=str, default=ROI_CONFIG_FILE, help="Đường dẫn file JSON cấu hình các khung ROI")
    parser.add_argument("--grid", action="store_true", default=True, help="Chỉ xét trong các khung ROI xác định (mặc định: Bật)")
    parser.add_argument("--no-grid", action="store_false", dest="grid", help="Quét toàn bộ khung hình")
    parser.add_argument("--draw-roi", action="store_true", help="Mở cửa sổ tự vẽ các khung xác định bằng chuột trước khi chạy")
    parser.add_argument("--redraw-roi", action="store_true", help="Bắt buộc mở cửa sổ vẽ lại ROI mới cho nguồn hiện tại")
    parser.add_argument("--max-frames", type=int, default=0, help="Số frame chạy tối đa (0 = toàn bộ video / chạy liên tục)")
    parser.add_argument("--skip-frames", type=int, default=0, help="Số frame bỏ qua giữa mỗi lần xử lý")
    parser.add_argument("--show", action="store_true", help="Hiển thị cửa sổ trực quan OpenCV")
    args = parser.parse_args()

    run_accident_detection(
        video_source=args.source,
        model_path=args.model,
        conf_threshold=args.conf,
        output_path=args.output,
        roi_file=args.roi_file,
        use_grid=args.grid,
        draw_roi=args.draw_roi,
        redraw_roi=args.redraw_roi,
        max_frames=args.max_frames,
        skip_frames=args.skip_frames,
        no_save=args.no_save,
        show=args.show,
    )


if __name__ == "__main__":
    main()
