"""Local SPECTER2 embeddings for semantic paper<->topic similarity.

Fully local, no API key. Loads allenai/specter2_base via transformers and returns
L2-normalized CLS embeddings, so cosine similarity is a plain dot product. Papers
are encoded as "title<sep>abstract" per the SPECTER2 recipe; topic anchors are
encoded from their natural-language descriptions. Runs on Apple MPS when available.
"""
import sys

MODEL = "allenai/specter2_base"
MAX_LEN = 512

_tok = None
_model = None
_device = None


def _load():
    global _tok, _model, _device
    if _model is not None:
        return
    import torch
    from transformers import AutoTokenizer, AutoModel
    if torch.cuda.is_available():
        _device = "cuda"                                  # Linux/NVIDIA
    elif torch.backends.mps.is_available():
        _device = "mps"                                   # Apple Silicon
    else:
        _device = "cpu"                                   # fallback (fine for ~1k abstracts)
    sys.stderr.write(f"  loading {MODEL} on {_device}...\n")
    _tok = AutoTokenizer.from_pretrained(MODEL)
    _model = AutoModel.from_pretrained(MODEL).to(_device).eval()


def sep_token():
    _load()
    return _tok.sep_token or "[SEP]"


def embed(texts, batch_size=32):
    """Return (N, D) float32 array of L2-normalized CLS embeddings."""
    import numpy as np
    import torch
    _load()
    vecs = []
    n = len(texts)
    with torch.no_grad():
        for i in range(0, n, batch_size):
            batch = texts[i:i + batch_size]
            enc = _tok(batch, padding=True, truncation=True,
                       max_length=MAX_LEN, return_tensors="pt").to(_device)
            cls = _model(**enc).last_hidden_state[:, 0, :]
            cls = torch.nn.functional.normalize(cls, dim=1)
            vecs.append(cls.cpu().numpy().astype("float32"))
            sys.stderr.write(f"  embedded {min(i + batch_size, n)}/{n}\r")
    sys.stderr.write("\n")
    return np.vstack(vecs)
