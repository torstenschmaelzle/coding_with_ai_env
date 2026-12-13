# Running St. Gallen Departure Board

Generated in P6 from the deployment view (ART-001, NOD-002). Kind: **web**.

## With Docker

```sh
docker compose -f 05-deploy/compose.yaml up --build
# then open http://localhost:8000/
```

## Without Docker

```sh
sh 05-deploy/run.sh
```

Health check: `/health` on port 8000
