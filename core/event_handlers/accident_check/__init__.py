"""
Package xử lý phát hiện tai nạn giao thông (Accident Detection Package).
Thuộc thư mục: core/event_handlers/accident_check/
"""

from .accident_check import (
    AccidentDetector,
    RFDETRAccidentNet,
    compute_box_iou,
    run_accident_detection,
    main,
)

__all__ = [
    "AccidentDetector",
    "RFDETRAccidentNet",
    "compute_box_iou",
    "run_accident_detection",
    "main",
]
