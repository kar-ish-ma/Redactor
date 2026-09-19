"""Export the YOLOv8 PyTorch checkpoints to ONNX for onnxruntime inference.

Runs in the training environment (requirements-train.txt):

    python scripts/export_onnx.py

Dynamic input shapes let the runtime use the same minimum-rectangle letterbox
as ultralytics' PyTorch predictor, which keeps detections identical.
"""
import os
import shutil

from ultralytics import YOLO

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADDONS = os.path.join(ROOT, "services", "addons")
MODELS = ["best.pt", "numPlateDetecModel.pt"]


def main():
    for name in MODELS:
        pt_path = os.path.join(ADDONS, name)
        exported = YOLO(pt_path).export(format="onnx", imgsz=640, dynamic=True, simplify=True, opset=17)
        target = os.path.splitext(pt_path)[0] + ".onnx"
        if os.path.abspath(exported) != os.path.abspath(target):
            shutil.move(exported, target)
        print(f"{name} -> {os.path.relpath(target, ROOT)} ({os.path.getsize(target) / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
