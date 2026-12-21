"""Run the preinstalled YOLOv5s .om on a test image and save an annotated JPG.

Uses the Huawei sample files already on the board:
  /home/HwHiAiUser/samples/notebooks/01-yolov5/{yolo.om,det_utils.py,coco_names.txt,world_cup.jpg}
The model inference itself runs through ais_bench.InferSession (CANN/ACL).
"""
import os
import sys
import time

import cv2
import numpy as np
import torch

SAMPLE_DIR = "/home/HwHiAiUser/samples/notebooks/01-yolov5"
sys.path.insert(0, SAMPLE_DIR)

from ais_bench.infer.interface import InferSession  # noqa: E402
from det_utils import letterbox, scale_coords, nms  # noqa: E402

CFG = {
    "conf_thres": float(os.environ.get("YOLO_CONF", "0.4")),
    "iou_thres": float(os.environ.get("YOLO_IOU", "0.5")),
    "input_shape": [640, 640],
}


def preprocess_image(image, cfg, bgr2rgb=True):
    img, scale_ratio, pad_size = letterbox(image, new_shape=cfg["input_shape"])
    if bgr2rgb:
        img = img[:, :, ::-1]
    img = img.transpose(2, 0, 1)
    return np.ascontiguousarray(img, dtype=np.float32), scale_ratio, pad_size


def get_labels(path):
    labels = {}
    with open(path) as f:
        for cat_id, label in enumerate(f.readlines()):
            labels[cat_id] = label.strip()
    return labels


def draw_bbox(bbox, img0, names):
    detections = []
    for idx, class_id in enumerate(bbox[:, 5]):
        conf = float(bbox[idx][4])
        if conf < 0.05:
            continue
        cid = int(class_id)
        box = [int(bbox[idx][0]), int(bbox[idx][1]), int(bbox[idx][2]), int(bbox[idx][3])]
        name = names.get(cid, str(cid))
        img0 = cv2.rectangle(img0, (box[0], box[1]), (box[2], box[3]), (0, 255, 0), 2)
        img0 = cv2.putText(img0, f"{name} {conf:.2f}", (box[0], max(18, box[1] - 6)),
                           cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 0), 2)
        detections.append((name, conf, box))
    return img0, detections


def main():
    image_path = os.environ.get("YOLO_IMAGE", os.path.join(SAMPLE_DIR, "world_cup.jpg"))
    output_path = os.environ.get("YOLO_OUTPUT", "/tmp/yolo_result.jpg")
    model_path = os.path.join(SAMPLE_DIR, "yolo.om")
    names = get_labels(os.path.join(SAMPLE_DIR, "coco_names.txt"))
    print("model=" + model_path, flush=True)
    print("image=" + image_path, flush=True)
    print("labels=" + str(len(names)), flush=True)
    image = cv2.imread(image_path)
    assert image is not None, "cv2.imread returned None: " + image_path
    print("image_shape=" + str(image.shape), flush=True)
    img, scale_ratio, pad_size = preprocess_image(image, CFG)
    print("input_shape=" + str(img.shape) + " dtype=" + str(img.dtype), flush=True)

    t0 = time.perf_counter()
    model = InferSession(0, model_path)
    print(f"InferSession init_ms={(time.perf_counter() - t0) * 1000:.1f}", flush=True)

    times = []
    output = None
    for i in range(2):
        t1 = time.perf_counter()
        output = model.infer([img])[0]
        times.append((time.perf_counter() - t1) * 1000)
        print(f"infer_run{i + 1}_ms={times[-1]:.1f}", flush=True)

    print("raw_output_shape=" + str(tuple(np.shape(output))), flush=True)
    output_t = torch.tensor(output)
    boxout = nms(output_t, conf_thres=CFG["conf_thres"], iou_thres=CFG["iou_thres"])
    pred_all = boxout[0].numpy() if boxout and len(boxout) else np.zeros((0, 6), dtype=np.float32)
    print("pred_shape=" + str(pred_all.shape), flush=True)
    if len(pred_all):
        scale_coords(CFG["input_shape"], pred_all[:, :4], image.shape, ratio_pad=(scale_ratio, pad_size))
        image_vis, detections = draw_bbox(pred_all, image.copy(), names)
        detections.sort(key=lambda x: x[1], reverse=True)
        print("detections=" + str(len(detections)), flush=True)
        for name, conf, box in detections[:30]:
            print(f"DET {name} {conf:.4f} {box[0]} {box[1]} {box[2]} {box[3]}", flush=True)
    else:
        image_vis = image.copy()
        print("detections=0", flush=True)
    ok = cv2.imwrite(output_path, image_vis, [cv2.IMWRITE_JPEG_QUALITY, 88])
    print("saved=" + output_path + " ok=" + str(ok), flush=True)
    # A smaller copy keeps serial transfer manageable for the dashboard.
    small = os.path.join("/tmp", "yolo_result_small.jpg")
    h, w = image_vis.shape[:2]
    scale = min(1.0, 960.0 / max(w, h))
    if scale < 1.0:
        small_img = cv2.resize(image_vis, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    else:
        small_img = image_vis
    cv2.imwrite(small, small_img, [cv2.IMWRITE_JPEG_QUALITY, 82])
    print("small=" + small, flush=True)
    print("RESULT OK", flush=True)


if __name__ == "__main__":
    main()
