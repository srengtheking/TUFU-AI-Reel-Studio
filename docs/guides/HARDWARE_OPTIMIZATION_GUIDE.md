# Hardware optimization guide / មគ្គុទ្ទេសក៍ផ្នែករឹង

## How the studio adapts (automatic)
- **Every start** (`setup.ps1`, `scripts\start-studio.ps1`, autostart) writes a Windows host snapshot
  (`data\hardware\host.json`: CPU, RAM, page file, GPUs/VRAM/driver/CUDA, drives, Docker engine and resources, native GPU
  services). Read-only queries, no secrets. Refresh any time: `scripts\check-hardware.ps1 -Snapshot`.
- The app keeps a **hardware ID** (`data\hardware\fingerprint.json`). When the CPU, RAM, GPU, driver or Docker engine
  changes, cached CUDA/NVENC results are dropped and encode benchmarks from the old setup are ignored, then measured
  again. No code change is needed after an upgrade or a move to another PC.
- **Profile** (`HARDWARE_PROFILE=AUTO`): CPU_ONLY, NVIDIA_LOW_VRAM (< 6 GB, also `GPU_LOW_VRAM`), NVIDIA_STANDARD,
  NVIDIA_HIGH_VRAM, GPU_ADVANCED, chosen from the GPU the process can actually see. A GPU profile without a visible GPU
  falls back to CPU (`CPU_FALLBACK_ENABLED=true`).
- **Encoder** (`NVENC_ENABLED=AUTO`): NVENC only after a real test encode works *and* this machine's own benchmark says
  it is faster; otherwise libx264.
- **Heavy AI lock**: one heavy model at a time across studio, worker and services (`app/heavy.py`). The Hardware page
  "Unload models" button frees Ollama (both the Docker one and the GPU one), the image model and VoxCPM.
- **Low disk**: heavy jobs pause below `MIN_FREE_DISK_GB` (default 30) and resume by themselves.

## GPU on this PC (Docker VMM engine)
The Docker VMM engine cannot pass the NVIDIA GPU into containers, so GPU AI runs as native Windows programs that listen
on 127.0.0.1 only (see LOCAL_GPU_SETUP.md):
- **Ollama for Windows** (GPU): used automatically for the Khmer model. `OLLAMA_GPU_URL=auto` means
  `http://host.docker.internal:11434` inside Docker; when the Docker Ollama lacks `OLLAMA_MODEL_KM` but the GPU Ollama
  has it, Khmer writing goes there. `OLLAMA_GPU_URL=off` disables this. English keeps using `OLLAMA_MODEL` on the main Ollama.
- **ComfyUI (local AI video)**: `scripts\start-local-ai.ps1 -Services comfyui`. Compose sets `COMFYUI_URL=auto`
  (= `http://host.docker.internal:8188` inside Docker; set your own URL in `.env` to override), and a ComfyUI found
  this way counts as free. The Realistic AI Video page then judges local models by ComfyUI's own GPU, not the
  container's. Verified 2026-12-12: worker container → Windows ComfyUI → Wan 2.1 T2V 1.3B, 2 s 480x832 clip in 477 s,
  motion check `generative_motion`.
- **Image service**: `scripts\start-local-ai.ps1 -Services imagegen`; set `IMAGEGEN_URL=http://host.docker.internal:8110`
  in `.env` to use it from Docker (not yet tested from Docker).

To get the GPU *inside* containers instead, Docker Desktop must use the WSL2 engine (Settings → General → "Use the
WSL 2 based engine"). That starts with an empty image/volume store and hides containers of the current engine
(including other apps' containers) until switched back; plan a rebuild (`setup.ps1 -Gpu`) and re-pull of the Ollama
models first.

## Docker memory
With Docker VMM, set memory in Docker Desktop → Settings → Resources (`.wslconfig` is ignored). This PC: 10 GB / 8 CPUs /
4 GB swap of 15.7 GB RAM. With the WSL2 engine, `.wslconfig` (`[wsl2] memory=…`) applies instead; run `wsl --shutdown`
after editing it.

## ខ្មែរ (សង្ខេប)
- រាល់ពេលចាប់ផ្ដើម studio វាវាស់កុំព្យូទ័រ Windows (CPU, RAM, GPU, ថាស) ហើយបង្ហាញនៅទំព័រ Hardware។
- ពេលផ្លាស់ប្ដូរផ្នែករឹង (កុំព្យូទ័រថ្មី បន្ថែម RAM ឬ GPU) កម្មវិធីបោះបង់លទ្ធផលតេស្តចាស់ ហើយវាស់ម្ដងទៀតដោយស្វ័យប្រវត្តិ។
- ម៉ាស៊ីន Docker VMM មិនអាចបញ្ជូន GPU ចូល container បានទេ។ ដូច្នេះការសរសេរភាសាខ្មែរប្រើ Ollama លើ Windows ដែលប្រើ GPU ដោយស្វ័យប្រវត្តិ។
- កំណត់អង្គចងចាំ Docker នៅ Docker Desktop → Settings → Resources (មិនមែន .wslconfig ទេ)។
- AI ធ្ងន់ដំណើរការម្ដងមួយៗ។ ប៊ូតុង "Unload models" បញ្ចេញ RAM/VRAM។
