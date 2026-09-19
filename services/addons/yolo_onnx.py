"""YOLOv8 object detection on onnxruntime.

Pre- and post-processing mirror the ultralytics 8.2.88 PyTorch predictor
(minimum-rectangle letterbox, per-class NMS, box rescaling) so the exported
models reproduce the original .pt detections. tests/test_onnx_detection.py
checks this against recorded PyTorch output.
"""
import os
import threading

import cv2
import numpy as np
import onnxruntime as ort

_MAX_NMS = 30000
_MAX_WH = 7680  # class offset so NMS never merges boxes of different classes


class YoloOnnxDetector:
    def __init__(self, model_path, imgsz=640, stride=32, iou_threshold=0.7, max_det=300):
        self.model_path = model_path
        self.imgsz = imgsz
        self.stride = stride
        self.iou_threshold = iou_threshold
        self.max_det = max_det
        self._session = None
        self._lock = threading.Lock()

    def _get_session(self):
        # Loaded on first use so importing the app stays cheap.
        if self._session is None:
            with self._lock:
                if self._session is None:
                    if not os.path.exists(self.model_path):
                        raise FileNotFoundError(f"ONNX model not found: {self.model_path}")
                    options = ort.SessionOptions()
                    threads = os.environ.get("ORT_NUM_THREADS")
                    if threads:
                        options.intra_op_num_threads = int(threads)
                    self._session = ort.InferenceSession(
                        self.model_path, sess_options=options, providers=["CPUExecutionProvider"]
                    )
        return self._session

    def _letterbox(self, img):
        h, w = img.shape[:2]
        r = min(self.imgsz / h, self.imgsz / w)
        new_w, new_h = int(round(w * r)), int(round(h * r))
        dw = ((self.imgsz - new_w) % self.stride) / 2
        dh = ((self.imgsz - new_h) % self.stride) / 2
        if (w, h) != (new_w, new_h):
            img = cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
        top, bottom = int(round(dh - 0.1)), int(round(dh + 0.1))
        left, right = int(round(dw - 0.1)), int(round(dw + 0.1))
        return cv2.copyMakeBorder(img, top, bottom, left, right, cv2.BORDER_CONSTANT, value=(114, 114, 114))

    def detect(self, image_bgr, conf_threshold):
        """Return [((x1, y1, x2, y2), conf), ...] in original image pixels."""
        session = self._get_session()
        padded = self._letterbox(image_bgr)
        blob = np.ascontiguousarray(padded[:, :, ::-1].transpose(2, 0, 1)[None]).astype(np.float32) / 255.0
        pred = session.run(None, {session.get_inputs()[0].name: blob})[0][0].T  # (anchors, 4 + classes)

        class_scores = pred[:, 4:]
        classes = class_scores.argmax(axis=1)
        conf = class_scores[np.arange(len(pred)), classes]
        keep = conf > conf_threshold
        if not keep.any():
            return []
        boxes, conf, classes = _xywh2xyxy(pred[keep, :4]), conf[keep], classes[keep]

        if len(conf) > _MAX_NMS:
            top = conf.argsort()[::-1][:_MAX_NMS]
            boxes, conf, classes = boxes[top], conf[top], classes[top]
        kept = _nms(boxes + classes[:, None] * _MAX_WH, conf, self.iou_threshold)[: self.max_det]
        boxes, conf = boxes[kept], conf[kept]

        h, w = image_bgr.shape[:2]
        ph, pw = padded.shape[:2]
        gain = min(ph / h, pw / w)
        pad_x = round((pw - w * gain) / 2 - 0.1)
        pad_y = round((ph - h * gain) / 2 - 0.1)
        boxes[:, [0, 2]] = ((boxes[:, [0, 2]] - pad_x) / gain).clip(0, w)
        boxes[:, [1, 3]] = ((boxes[:, [1, 3]] - pad_y) / gain).clip(0, h)
        return [(tuple(float(v) for v in box), float(c)) for box, c in zip(boxes, conf)]


def _xywh2xyxy(xywh):
    xyxy = np.empty_like(xywh)
    half_w, half_h = xywh[:, 2] / 2, xywh[:, 3] / 2
    xyxy[:, 0] = xywh[:, 0] - half_w
    xyxy[:, 1] = xywh[:, 1] - half_h
    xyxy[:, 2] = xywh[:, 0] + half_w
    xyxy[:, 3] = xywh[:, 1] + half_h
    return xyxy


def _nms(boxes, scores, iou_threshold):
    """Greedy NMS, same semantics as torchvision.ops.nms."""
    x1, y1, x2, y2 = boxes.T
    areas = (x2 - x1) * (y2 - y1)
    order = scores.argsort(kind="stable")[::-1]
    keep = []
    while order.size:
        i = order[0]
        keep.append(i)
        rest = order[1:]
        iw = np.clip(np.minimum(x2[i], x2[rest]) - np.maximum(x1[i], x1[rest]), 0, None)
        ih = np.clip(np.minimum(y2[i], y2[rest]) - np.maximum(y1[i], y1[rest]), 0, None)
        inter = iw * ih
        iou = inter / (areas[i] + areas[rest] - inter)
        order = rest[iou <= iou_threshold]
    return np.array(keep, dtype=np.int64)
