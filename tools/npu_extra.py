"""Focused follow-up NPU tests: warmed matmul latency, CE, FP16, small CNN."""
import time
import traceback

import torch
import torch_npu
import torch.nn as nn

DEV = "npu:0"
print("torch=" + torch.__version__, flush=True)
print("torch_npu=" + torch_npu.__version__, flush=True)
torch.npu.set_device(0)
torch.manual_seed(2026)
print("device_name=" + str(torch.npu.get_device_name(0)), flush=True)
passed = 0
failed = 0


def case(name, fn):
    global passed, failed
    try:
        torch.npu.synchronize()
        start = time.perf_counter()
        detail = fn()
        torch.npu.synchronize()
        elapsed = (time.perf_counter() - start) * 1000
        passed += 1
        print(f"PASS {name} time_ms={elapsed:.2f} {detail}", flush=True)
    except Exception as exc:
        failed += 1
        print(f"FAIL {name} {type(exc).__name__}: {exc}", flush=True)
        traceback.print_exc()
        try:
            torch.npu.synchronize()
        except Exception:
            pass


def matmul_warm():
    x = torch.randn((512, 512), device=DEV, dtype=torch.float16)
    y = torch.randn((512, 512), device=DEV, dtype=torch.float16)
    z = x @ y
    torch.npu.synchronize()
    assert bool(torch.isfinite(z).all().cpu().item())
    times = []
    for _ in range(5):
        t0 = time.perf_counter()
        z = x @ y
        torch.npu.synchronize()
        times.append((time.perf_counter() - t0) * 1000)
    return "repeat_ms=" + ",".join(f"{t:.2f}" for t in times)


def cross_entropy_case():
    logits = torch.randn((64, 10), device=DEV)
    labels = (torch.arange(64) % 10).to(DEV)
    loss = torch.nn.functional.cross_entropy(logits, labels)
    value = float(loss.cpu().item())
    assert value == value, "loss is NaN"
    return "loss=" + f"{value:.4f}"


def fp16_case():
    a = torch.ones(1024, device=DEV, dtype=torch.float16)
    b = torch.full((1024,), 2.0, device=DEV, dtype=torch.float16)
    s = (a + b).sum().cpu().item()
    assert s == 3072.0, s
    return "sum=" + str(s)


class TinyNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.net = nn.Sequential(
            nn.Conv2d(3, 8, 3, padding=1),
            nn.ReLU(),
            nn.MaxPool2d(2),
            nn.Conv2d(8, 16, 3, padding=1),
            nn.ReLU(),
            nn.MaxPool2d(2),
            nn.Flatten(),
            nn.Linear(16 * 8 * 8, 10),
        )

    def forward(self, x):
        return self.net(x)


def tiny_cnn_inference_case():
    model = TinyNet().eval().to(DEV)
    x = torch.randn((4, 3, 32, 32), device=DEV)
    with torch.no_grad():
        y = model(x)
    shape = tuple(y.shape)
    finite = bool(torch.isfinite(y).all().cpu().item())
    assert shape == (4, 10), shape
    assert finite
    return "tiny_cnn shape=" + str(shape) + " finite=True"


case("matmul_512_warm_and_5_repeats", matmul_warm)
case("cross_entropy", cross_entropy_case)
case("add_fp16", fp16_case)
case("tiny_cnn_forward", tiny_cnn_inference_case)
try:
    print("memory_allocated_mb=" + f"{torch.npu.memory_allocated() / 1048576:.1f}", flush=True)
    print("memory_reserved_mb=" + f"{torch.npu.memory_reserved() / 1048576:.1f}", flush=True)
    torch.npu.empty_cache()
except Exception:
    traceback.print_exc()
print(f"RESULT passed={passed} failed={failed}", flush=True)
raise SystemExit(0 if failed == 0 else 1)
