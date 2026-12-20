# SquareStack AI

Independent Romanian AI assistant project. No OpenAI API, no hosted proprietary model, and no pretrained weights.

## Current implementation
- FastAPI chat application and responsive Romanian interface.
- SQLite conversation history, per-conversation notes, and local document storage.
- Basic keyword retrieval from uploaded TXT, Markdown, and CSV documents.
- Decoder-only Transformer model initialized from random weights: 6 layers, 6 attention heads, 384 embedding dimensions, 256-token context.
- Separate local training script. The model is NOT trained yet; the starter corpus is only a smoke-test seed and is far too small for useful language ability.

## Run the web app
Python 3.11+:
```bash
pip install -r requirements.txt
uvicorn app:app --reload
```

Open http://127.0.0.1:8000.

## Train the model from scratch
Install PyTorch for your machine (GPU/CUDA if available):
```bash
pip install torch
python train.py --data data/corpus.txt --steps 3000
```
Add a large, diverse, legally usable Romanian training corpus before expecting useful language generation. Training a medium model requires substantial compute; Render's free web service is for the chat API, not full model training. Copy the resulting `data/squarestack-medium.pt` into the service's persistent data directory to enable local inference. Never upload private training documents to a public repository.

## Persistent storage on Render
The default SQLite database is stored in `data/`. Render free instances have ephemeral filesystems, so local memory and uploaded files can be lost after redeploy/restart. To retain them, configure a paid persistent disk and set `DATA_DIR` to its mount path (for example `/var/data`). The app does not silently create or purchase paid resources.

## Safety and privacy
This is an early prototype. Do not upload passwords, financial records, or highly sensitive documents. Add authentication and per-user authorization before making it a multi-user public service.
