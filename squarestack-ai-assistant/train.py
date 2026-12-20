"""Train SquareStack AI medium Transformer from random initialization.

Run locally or on a GPU machine:
  pip install -r requirements.txt
  pip install torch
  python train.py --data data/corpus.txt --steps 3000

This is a starter training pipeline, not a claim that the model is already trained.
"""
import argparse, json, os, time
import torch
from model import ModelConfig, SquareStackTransformer, encode

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data", default="data/corpus.txt")
    p.add_argument("--steps", type=int, default=3000)
    p.add_argument("--batch-size", type=int, default=16)
    p.add_argument("--out", default="data/squarestack-medium.pt")
    args = p.parse_args()
    if not os.path.exists(args.data):
        raise SystemExit(f"Lipsește corpusul de antrenare: {args.data}")
    text = open(args.data, encoding="utf-8").read()
    tokens = torch.tensor(encode(text), dtype=torch.long)
    cfg = ModelConfig()
    if len(tokens) < cfg.block_size + 2:
        raise SystemExit("Corpusul este prea mic. Adaugă mai multe texte curate în română.")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = SquareStackTransformer(cfg).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=3e-4)
    print(f"Dispozitiv: {device}; parametri: {sum(x.numel() for x in model.parameters()):,}")
    model.train()
    for step in range(args.steps):
        starts = torch.randint(0, len(tokens) - cfg.block_size - 1, (args.batch_size,))
        x = torch.stack([tokens[s:s+cfg.block_size] for s in starts]).to(device)
        y = torch.stack([tokens[s+1:s+cfg.block_size+1] for s in starts]).to(device)
        _, loss = model(x, y)
        optimizer.zero_grad(set_to_none=True); loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optimizer.step()
        if step % 100 == 0:
            print(f"pas {step}/{args.steps} - loss {loss.item():.4f}")
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    torch.save({"config": cfg.__dict__, "state_dict": model.state_dict()}, args.out)
    print(f"Model salvat: {args.out}")

if __name__ == "__main__": main()
