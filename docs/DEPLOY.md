# Deploying the dashboard to Google Cloud Run

The deployed dashboard is a **read-only results view**: held-out results, win rate by epoch (epoch 0 to final)
and the per-epoch placement heatmap, read from `runs/`. It cannot start matches (`CR_DASHBOARD_READONLY=1` is set
in the image), because a cloud container has no phone. The live phone view needs the local setup in the README.

## One-time

```bash
gcloud auth login
gcloud config set project YOUR_PROJECT_ID
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com
```

## Deploy

From the repository root:

```bash
gcloud run deploy cr-agent-dashboard \
  --source . \
  --region asia-south1 \
  --allow-unauthenticated \
  --memory 512Mi \
  --max-instances 2
```

`--source .` builds the `Dockerfile` with Cloud Build. The command prints the service URL
(`https://cr-agent-dashboard-xxxxx-el.a.run.app`); put it in the submission form.

## Test the image locally

```bash
docker build -t cr-agent-dashboard .
docker run --rm -p 8080:8080 cr-agent-dashboard      # http://localhost:8080
```

## Notes

- The image installs only `requirements-dashboard.txt` (no PyTorch, no OpenCV) and runs as a non-root user.
- The container listens on `$PORT` on all interfaces; the local `.streamlit/config.toml` binds `127.0.0.1`
  and is overridden by the command-line flags in the `Dockerfile`.
- No secrets or environment variables are required.
