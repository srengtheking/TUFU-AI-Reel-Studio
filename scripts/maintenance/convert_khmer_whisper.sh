#!/bin/sh
# Convert seanghay/whisper-small-khmer-v2 (Apache-2.0) to CTranslate2 int8 for faster-whisper.
# Runs in a throw-away container; torch/transformers are installed only inside it (~1.2 GB download):
#   docker compose run --rm --no-deps -v ./scripts:/job:ro -v ./data/models:/models --entrypoint sh worker /job/convert_khmer_whisper.sh
# Then set WHISPER_MODEL_KM=whisper-small-khmer-v2-ct2 in .env and restart.
set -e
pip install -q --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
pip install -q --no-cache-dir "transformers>=4.40" sentencepiece
python - <<'PY'
from huggingface_hub import snapshot_download
p = snapshot_download("seanghay/whisper-small-khmer-v2", local_dir="/tmp/src",
    allow_patterns=["*.json", "merges.txt", "model.safetensors", "README.md"])
print("downloaded", p)
PY
ct2-transformers-converter --model /tmp/src --output_dir /models/whisper-small-khmer-v2-ct2 \
  --quantization int8 --copy_files tokenizer.json preprocessor_config.json --force
cp /tmp/src/README.md /models/whisper-small-khmer-v2-ct2/SOURCE_MODEL_CARD.md
echo "Converted from https://huggingface.co/seanghay/whisper-small-khmer-v2 (Apache-2.0) with ctranslate2 int8" > /models/whisper-small-khmer-v2-ct2/PROVENANCE.txt
ls -la /models/whisper-small-khmer-v2-ct2
