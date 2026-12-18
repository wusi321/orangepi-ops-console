"""Run small but real torch_npu compute tests on the board (uploaded to /tmp)."""
import time
import traceback

import torch
import torch_npu

DEV = "npu:0"
print("torch=" + torch.__version__, flush=True)
print("torch_npu=" + torch_npu.__version__, flush=True)
print("npu_available=" + str(torch.npu.is_available()), flush=True)
print("npu_count=" + str(torch.npu.device_count()), flush=True)
if not torch.npu.is_available():
    raise SystemExit(2)
torch.npu.set_device(0)
print("device_name=" + str(torch.npu.get_device_name(0)), flush=True)
torch.manual_seed(1234)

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


def add_case():
    a = torch.tensor([1.0, 2.0, 3.0], device=DEV)
    b = torch.tensor([4.0, 5.0, 6.0], device=DEV)
    c = (a + b).cpu().tolist()
    assert c == [5.0, 7.0, 9.0], c
    return "add=" + str(c)


def matmul_case():
    x = torch.randn((1024, 1024), device=DEV, dtype=torch.float16)
    y = torch.randn((1024, 1024), device=DEV, dtype=torch.float16)
    z = x @ y
    finite = bool(torch.isfinite(z).all().cpu().item())
    assert finite, "non-finite matmul output"
    return "shape=" + str(tuple(z.shape)) + " finite=True"


def conv_case():
    conv = torch.nn.Conv2d(3, 16, 3, padding=1).to(DEV)
    x = torch.randn((1, 3, 64, 64), device=DEV)
    y = conv(x)
    shape = tuple(y.shape)
    assert shape == (1, 16, 64, 64), shape
    return "shape=" + str(shape)


def train_step_case():
    layer = torch.nn.Linear(128, 16).to(DEV)
    x = torch.randn((32, 128), device=DEV, requires_grad=True)
    y = layer(x)
    loss = y.square().mean()
    loss.backward()
    assert x.grad is not None
    assert bool(torch.isfinite(x.grad).all().cpu().item())
    return "loss=" + f"{loss.item():.4f}" + " grad_shape=" + str(tuple(x.grad.shape))


def softmax_case():
    x = torch.randn((512, 128), device=DEV)
    y = torch.softmax(x, dim=-1)
    sums = y.sum(dim=-1)
    assert torch.allclose(sums, torch.ones_like(sums), atol=1e-3), sums.mean().item()
    return "row_sum_mean=" + f"{sums.mean().item():.6f}"


def cross_entropy_case():
    logits = torch.randn((64, 10), device=DEV)
    labels = torch.randint(0, 10, (64,), device=DEV)
    loss = torch.nn.functional.cross_entropy(logits, labels)
    assert bool(torch.isfinite(loss).cpu().item())
    return "loss=" + f"{loss.item():.4f}"


def fp16_case():
    a = torch.ones(1024, device=DEV, dtype=torch.float16)
    b = torch.full((1024,), 2.0, device=DEV, dtype=torch.float16)
    s = (a + b).sum().cpu().item()
    assert s == 3072.0, s
    return "sum=" + str(s)


def resnet18_case():
    import torchvision

    model = torchvision.models.resnet18(weights=None).eval().to(DEV)
    x = torch.randn((1, 3, 224, 224), device=DEV)
    with torch.no_grad():
        y = model(x)
        finite = bool(torch.isfinite(y).all().cpu().item())
    shape = tuple(y.shape)
    assert shape == (1, 1000), shape
    assert finite, "non-finite ResNet18 output"
    return "resnet18_random_weights shape=" + str(shape) + " finite=True"


for name, fn in [
    ("add", add_case),
    ("matmul_fp16_1024", matmul_case),
    ("conv2d", conv_case),
    ("linear_forward_backward", train_step_case),
    ("softmax", softmax_case),
    ("cross_entropy", cross_entropy_case),
    ("add_fp16", fp16_case),
    ("resnet18_forward", resnet18_case),
]:
    case(name, fn)

print("memory_allocated_mb=" + f"{torch.npu.memory_allocated() / 1048576:.1f}", flush=True)
print("memory_reserved_mb=" + f"{torch.npu.memory_reserved() / 1048576:.1f}", flush=True)
torch.npu.empty_cache()
print(f"RESULT passed={passed} failed={failed}", flush=True)
raise SystemExit(0 if failed == 0 else 1)
