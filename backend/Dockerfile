# CallShield backend: FastAPI + SpeechBrain voice model, CPU only.
#
# Build (from backend/):   docker build --platform linux/amd64 -t callshield-backend .
# Run:                     docker run -p 8000:8000 --env-file .env callshield-backend
#
# Works on any Docker host (Hugging Face Spaces, Railway, Fly.io, Cloud Run).
# The host's PORT variable is respected; it defaults to 8000.
# Secrets come from the host's environment settings, never from this image.

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Run as a regular user (uid 1000). Some hosts, like Hugging Face Spaces, require it.
# The app folders are created here, as root, and handed to that user: the classic
# Docker builder (used by Google Cloud Build) would otherwise create WORKDIR owned
# by root, and the app user couldn't create the model folder inside it.
RUN useradd --create-home --uid 1000 app \
    && mkdir -p /home/app/backend/pretrained_models \
    && chown -R app:app /home/app
USER app
ENV HOME=/home/app \
    PATH=/home/app/.local/bin:$PATH
WORKDIR /home/app/backend

# 1. CPU-only PyTorch first. The default Linux wheels bundle CUDA (several GB),
#    which a CPU server never uses. Versions match uv.lock.
RUN pip install --user \
        --index-url https://download.pytorch.org/whl/cpu \
        torch==2.9.1 torchaudio==2.9.1

# 2. Everything else at the exact versions in uv.lock (see requirements.txt), so the
#    image runs what the tests ran on, not whatever is newest on build day.
#    Only requirements.txt is copied here, so code changes don't redo this slow layer.
COPY --chown=app:app requirements.txt ./
RUN pip install --user -r requirements.txt

# 3. Application code.
COPY --chown=app:app app ./app

# 4. Download the voice model during the build, so the first call doesn't wait
#    on a download (and a host without outbound access still works).
RUN python -c "from app.services.voice_embedding import VoiceEmbedding; VoiceEmbedding()._load_model()"

ENV PORT=8000
EXPOSE 8000

# One worker on purpose: live call state is kept in memory, so every request
# for a call must reach the same process.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --workers 1"]
