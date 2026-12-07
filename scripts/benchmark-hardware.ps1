# Measure this PC with the running studio: video encoding (libx264 and, if verified, NVENC), Ollama text speed, and
# the real CUDA test. Results are stored in data\hardware\benchmarks.jsonl and shown on the Hardware page.
# Usage: powershell -ExecutionPolicy Bypass -File scripts\benchmark-hardware.ps1
param([int]$Port = 8090)
$ErrorActionPreference = "Stop"
$base = "http://127.0.0.1:$Port"
"Hardware (with CUDA test) ..."
$h = Invoke-RestMethod -TimeoutSec 300 -Uri "$base/api/hardware?deep=true"
"  profile: $($h.profile.name)   encoder: $($h.encoder)   CUDA: $($h.cuda.available)   GPU: $(@($h.gpu.gpus | ForEach-Object { $_.name }) -join ', ')"
"Benchmarks (this takes a few minutes; heavy AI runs one at a time) ..."
$b = Invoke-RestMethod -Method Post -TimeoutSec 1800 -Uri "$base/api/hardware/benchmark?ollama=true"
$b.results | ForEach-Object { if ($_.error) { "  {0}: ERROR {1}" -f $_.task, $_.error } else { "  {0}: {1} s {2}" -f $_.task, $_.seconds, $(if ($_.realtime_x) { "($($_.realtime_x)x realtime)" } elseif ($_.tokens_per_s) { "($($_.tokens_per_s) tokens/s)" } else { "" }) } }
