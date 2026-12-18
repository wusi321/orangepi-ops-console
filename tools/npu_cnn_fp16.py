"""Check the tiny CNN inference path in FP16 (the dtype the op library supports)."""
import time
import traceback

import torch
import torch_npu
import torch.nn as nn

DEV = "npu:0"
torch.npu.set_device(0)
torch.manual_seed(2026)
print("torch=" + torch.__version__, "torch_npu=" + torch_npu.__version__, flush=True)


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


try:
    t0 = time.perf_counter()
    model = TinyNet().eval().to(DEV).half()
    x = torch.randn((4, 3, 32, 32), device=DEV, dtype=torch.float16)
    with torch.no_grad():
        y = model(x)
    torch.npu.synchronize()
    elapsed = (time.perf_counter() - t0) * 1000
    shape = tuple(y.shape)
    finite = bool(torch.isfinite(y).all().cpu().item())
    assert shape == (4, 10), shape
    assert finite, "non-finite output"
    print(f"PASS tiny_cnn_fp16_forward time_ms={elapsed:.2f} shape={shape} finite=True", flush=True)
    print("output_mean=" + f"{y.float().mean().cpu().item():.6f}", flush=True)
    print("RESULT passed=1 failed=0", flush=True)
except Exception as exc:
    print(f"FAIL tiny_cnn_fp16_forward {type(exc).__name__}: {exc}", flush=True)
    traceback.print_exc()
    print("RESULT passed=0 failed=1", flush=True)
    raise SystemExit(1)
