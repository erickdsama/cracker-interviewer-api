#!/usr/bin/env sh
# Downloads a multilingual Whisper ggml model into audio/models/.
# small (~470 MB) is the default: good Spanish/English accuracy on CPU.
# Use base (~140 MB) on slow machines, medium (~1.5 GB) for best accuracy.
set -eu
size="${1:-small}"
dir="$(cd "$(dirname "$0")/.." && pwd)/models"
mkdir -p "$dir"
url="https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-${size}.bin"
echo "Downloading $url"
curl -L --fail -o "$dir/ggml-${size}.bin.part" "$url"
mv "$dir/ggml-${size}.bin.part" "$dir/ggml-${size}.bin"
echo "Saved $dir/ggml-${size}.bin"
