# Hardware guide

`app/hardware.py` is the application’s hardware profile and encoder authority. CPU is the clean-install default. On supported NVIDIA machines, run `scripts/check-gpu.ps1` after the CPU image is built to verify GPU visibility and an NVENC encode in Docker. Setup uses the saved verification for automatic GPU selection, and `-Cpu` forces the CPU profile. Migrations discard the old computer’s verification marker.

See [NVIDIA setup](../guides/NVIDIA_GPU_SETUP_GUIDE.md) and [video compatibility](../testing/VIDEO_MODEL_COMPATIBILITY.md). The GPU Compose overlay can be validated on a CPU machine. Model inference, CUDA libraries and VRAM claims still require a compatible machine and live tests.
