# HIRO on Kubernetes

Cloud-ready manifests for the HIRO platform. The app is stateless, so scaling is
just replicas; state lives in Postgres and Redis.

## Prerequisites
1. **Build & push the image** to a registry your cluster can pull:
   ```bash
   docker build -t <registry>/hiro:latest .
   docker push <registry>/hiro:latest
   ```
   Then set that image in `20-migrate-job.yaml`, `30-api.yaml`, `31-worker.yaml`.
2. **Ollama** must be reachable at `OPENAI_BASE_URL`. Options: run it on a GPU node
   pool as its own Deployment/Service, or point at an external host. (No manifest is
   included — Ollama's needs are hardware-specific.)
3. An **ingress controller** (nginx) and, for TLS, **cert-manager**.
4. For production, prefer **managed Postgres (with pgvector) and managed Redis** and
   delete `10-postgres.yaml` / `11-redis.yaml`, pointing the Secret URLs at them.

## Deploy
```bash
kubectl apply -f 00-namespace.yaml
cp 01-secret.example.yaml 01-secret.yaml   # edit real values (JWT_SECRET etc.)
kubectl apply -f 01-secret.yaml
kubectl apply -f 10-postgres.yaml -f 11-redis.yaml
kubectl -n hiro rollout status deploy/postgres

kubectl apply -f 20-migrate-job.yaml       # runs alembic upgrade head
kubectl -n hiro wait --for=condition=complete job/hiro-migrate --timeout=120s

kubectl apply -f 30-api.yaml -f 31-worker.yaml -f 40-hpa.yaml -f 50-ingress.yaml
kubectl -n hiro get pods
```

Scale workers manually any time: `kubectl -n hiro scale deploy/hiro-worker --replicas=5`
(or let the HPA do it).

## Notes
- **Autoscaling:** the HPA uses CPU. The *right* signal for workers is Redis queue
  depth — install **KEDA** and add a `ScaledObject` watching the `hiro:turns` list
  length so workers scale on backlog, not CPU.
- **Code sandbox:** `run_python` needs a Docker daemon and is auto-disabled in-cluster.
  For untrusted code execution in production use a sandboxed runtime (gVisor/Kata) or a
  dedicated microVM service.
- **Streaming:** the ingress read-timeout is raised so SSE runs aren't cut off.
- **Object storage:** add MinIO or point at S3/GCS for RAG document files at scale.
