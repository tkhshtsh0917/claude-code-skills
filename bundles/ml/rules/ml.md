# ML and IR

Standards for writing and reviewing ML and IR code. The `ml-reviewer` agent checks more in detail.

- Numerics: mask padded positions before softmax and log-sum-exp; watch fp16 and bf16 overflow, epsilon placement, the axis of each reduction and loss reduction with padding.
- Data: no leakage across query, user, session or time splits; no tuning on the test split; no train/serve skew in preprocessing or tokenization.
- Test split: keep it out of Claude's reach by settings, not by asking. In the project's `.claude/settings.json`, deny `Read(./data/test/**)` (your test path) and list the folder in `sandbox.filesystem.denyRead` (`"./data/test"`: on Linux and WSL2 a wildcard there works only in some places, such as a trailing `/**`, so name the folder itself). Run the final test evaluation yourself, outside Claude Code, and give Claude only the numbers.
- Metrics: nDCG takes its ideal DCG from all judged documents; queries without relevant documents count; say whether averages are macro or micro.
- Sampling: negatives must not contain positives; a logQ correction subtracts the log of the sampling probability.
- Reproducibility: derive random seeds from named values per purpose, and record the config, git commit and data version with every result. Do not draw conclusions from a single seed or without confidence intervals.
- Models and data: load weights from safetensors (`use_safetensors=True`); never `torch.load` a file from outside the project without `weights_only=True`, and use PyTorch 2.6 or later. Pin Hugging Face models and datasets to a commit (`revision=`), and use `trust_remote_code=True` only after reading the remote code.
