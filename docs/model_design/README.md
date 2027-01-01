# Original model design

## Choice of architecture

The first release uses a compact **decoder-only transformer** (`tiny_transformer`, `intelligence/models/tiny_transformer.py`). The reasoning:

- It is a real sequence model with end-to-end differentiable training and measurable held-out loss.
- A small transformer trains in seconds on CPU (the reference baseline: 10.8 s for 120 steps on 2 CPU cores), which makes automated tests and iterative candidate training practical.
- It is stable and easy to inspect. Alternatives were considered and left for later milestones (see the roadmap): RNN/LSTM (simpler but weaker long-range pattern use), state-space models (more implementation risk than value at this size), memory-augmented networks and mixture-of-experts (more parameters and tuning than the current data supports), neural-symbolic hybrids (partially present through the separate deterministic tool layer, not learned end-to-end).

Originality: every model component is implemented in this project using basic PyTorch tensor/autograd operations. No `nn.Transformer` module, no `transformers`/`tiktoken`/`sentencepiece`, no downloaded weights. Initialization is random (`normal_(0, 0.02)`, residual outputs scaled by `1/sqrt(2*n_layer)`); the output head is tied to the token embedding.

## Architecture

```
Token IDs (B, T)
  → token embedding (vocab_size × n_embd) + learned position embedding (block_size × n_embd)
  → dropout
  → N × Block:
        x = x + CausalSelfAttention(LayerNorm(x))
        x = x + MLP(LayerNorm(x))          # Linear(n_embd→4*n_embd), GELU, Linear(→n_embd)
  → LayerNorm
  → Linear(n_embd→vocab_size, tied weights)
  → logits and cross-entropy loss (next-token prediction)
```

- **Attention:** `CausalSelfAttention` computes Q, K, V with one `Linear(n_embd, 3*n_embd, bias=False)`, splits heads, computes scaled dot-product scores with a lower-triangular mask, softmax, then concatenates heads and projects.
- **Tokenizer:** `ByteBPETokenizer` (`intelligence/tokenizer/bpe.py`). Starts with 256 raw byte tokens + `<|end|>` token (ID 256); iteratively merges the most frequent adjacent token pair seen at least twice until the target vocabulary size is reached. `encode(text, add_end=True)` and `decode(ids)` round-trip UTF-8 bytes; merges are saved in checkpoints/`tokenizer.json`.
- **Generation:** temperature scaling + top-k filtering with a deterministic seeded generator option; `END_ID` stops generation; input is truncated to the context window. Context window is 96 tokens in the baseline — this is a real model limit, not a usage quota.
- **Evaluation:** `NeuralEngine.evaluate(texts)` builds one token stream with document boundaries, counts next-token predictions, and returns mean cross-entropy loss, perplexity (`exp(loss)`) and token accuracy.

## Configurations

| Setting | Reference baseline | Limits in admin API |
|---|---|---|
| `vocab_size` | 320 (byte BPE, 63 merges) | 257–2000 |
| `block_size` (context) | 96 | 16–256 |
| `n_layer` | 2 | 1–6 |
| `n_head` | 4 | 1–8 |
| `n_embd` | 96 | 16–256, divisible by `n_head` |
| `batch_size` | 16 | 1–64 |
| `steps` | 120 for baseline; candidates default 60–160 | capped by `TRAINING_MAX_STEPS` (default 400) |
| optimizer | AdamW, decoupled weight decay 0.01 | fixed in training loop |
| LR | 0.003 peak, warmup 20 then cosine decay to 0.0001 (or 5% of peak) | configurable 1e-5–0.05 |
| dropout | 0.0 | configurable via config if used outside API |
| gradient clipping | max norm 1.0 | fixed default |
| seed | 1337 | configurable |
| device | CPU (CUDA if available when training scripts run on a GPU host) | hardware dependent |

Parameter count = `vocab_size*n_embd + block_size*n_embd + n_layer*(4*n_embd^2 + 2*n_embd*(4*n_embd) + 2*n_embd) + n_embd` plus embeddings; for `vocab=320, block=96, layer=2, n_embd=96` it is exactly **262,080**. Counts are stored per model and shown in the UI.

## Capabilities and limitations

- Learns distributional patterns of the training text (byte-BPE token sequences). It can complete short prompts in the style of the seed corpus and improve its loss measurably with more or better approved data.
- It does **not** have world knowledge beyond its small training data, cannot reliably follow multi-turn instructions, and cannot do arithmetic beyond pattern memorization. Arithmetic, number analysis, reports, memory and knowledge lookup are handled by deterministic tools and are labeled separately.
- A candidate model is scored against the baseline on the same held-out test split. A lower loss is evidence of better next-token modeling on that data; it is not evidence of general intelligence. Training reports include this limitation.
- Future work: larger vocabularies and context, RoPE or relative positions, incremental KV cache, internally trained embeddings for semantic retrieval, and larger models on GPU hosts. None of these are claimed today.
