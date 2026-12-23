# Models

No offline ML model has been adopted in v1. The pipeline uses deterministic
FFmpeg/FFprobe, numpy signal extraction and game profile scaffolds only.

Any future model must pass the adoption gate in runbook Section 6.3: source,
licence, checksum, runtime, memory, latency, benchmark against the non-ML
baseline, no runtime downloads and no network calls during analysis. Weights
belong in this folder and are ignored by Git.
