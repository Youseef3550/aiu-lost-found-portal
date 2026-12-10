# AIU Campus Lost & Found Portal

CSE363 Cloud Computing project: a Flask + PostgreSQL web app, containerized with Docker Compose and
deployed on AWS (EC2, VPC, IAM instance role, EBS, S3). Students report lost/found items with an optional
photo; staff mark items as claimed. **Synthetic test data only.**

```
Browser ──► Internet Gateway ──► EC2 (public subnet 10.0.1.0/24, SG: 8000 + SSH from team IP)
                                   └─ Docker Compose network "backend"
                                        ├─ web  (Flask/gunicorn, published port 8000)
                                        └─ db   (PostgreSQL, port NOT published) ── bind mount ──► EBS volume
                                   web ──(LabRole instance profile)──► private versioned S3 bucket (presigned URLs)
Private subnet 10.0.2.0/24: created, no route to the IGW, no NAT, reserved for internal tier.
```

## Repository layout
| Path | Purpose |
|------|---------|
| `app/` | Flask app (`app.py`), templates, CSS, `requirements.txt` |
| `Dockerfile`, `compose.yaml`, `.dockerignore`, `.env.example` | Container setup |
| `docker/Dockerfile.naive` | Baseline used only for the image-size comparison |
| `scripts/` | AWS provisioning, EC2/EBS setup, AWS CLI ops, snapshots, measurement, cleanup |
| `tests/smoke.sh`, `docs/TEST_LOG.md` | Automated smoke test and the test record template |

## 1. Run locally (Milestone B vertical slice)
Prerequisites: Docker Desktop (or Docker Engine + Compose v2).
```bash
cp .env.example .env          # then edit every "change-me"
docker compose up -d --build
docker compose ps             # db becomes "healthy", then web starts
open http://localhost:8000    # or just browse to it
./tests/smoke.sh --recreate   # T1-T3
```
Locally `S3_BUCKET` is empty, so photos are stored in the `uploads` Docker volume instead of S3.
Staff sign-in uses `STAFF_PASSWORD` from `.env`.

## 2. Deploy on AWS (Learner Lab, us-east-1)
Start the lab, copy the temporary credentials from **AWS Details** into your shell (`export AWS_ACCESS_KEY_ID=...`
etc.; never commit them). Run these from your laptop:
```bash
MY_IP=$(curl -s https://checkip.amazonaws.com) ./scripts/provision-network.sh   # VPC, subnets, IGW, routes, SG
./scripts/launch-instance.sh        # EC2 + LabInstanceProfile + 10 GB EBS data volume
./scripts/create-bucket.sh          # private versioned bucket; prints S3_BUCKET=...
```
Then SSH in (`ssh -i labsuser.pem ubuntu@<public-ip>`) and run:
```bash
git clone <your-repo-url> app && cd app
./scripts/bootstrap-ec2.sh          # Docker, Compose, AWS CLI; log out/in afterwards
./scripts/setup-ebs.sh              # format (if empty) + mount EBS at /mnt/ebs-data
cp .env.example .env                # set secrets, S3_BUCKET=<bucket>, DB_DATA_DIR=/mnt/ebs-data/postgres
docker compose up -d --build
BASE_URL=http://localhost:8000 ./tests/smoke.sh
```
Browse to `http://<public-ip>:8000`. The public IP changes after every stop/start; record the new one.

### Things that commonly go wrong
- **S3 `NoCredentialsError` inside the container** - IMDS hop limit is 1. `launch-instance.sh` sets it to 2; fix an existing
  instance with `aws ec2 modify-instance-metadata-options --instance-id <id> --http-put-response-hop-limit 2 --http-endpoint enabled`.
- **Postgres refuses to start on the EBS mount** - never mount the volume root as the data directory (`lost+found`);
  this project uses the `postgres/` subfolder and `PGDATA=.../pgdata`.
- **Volume not mounted after stop/start** - `/etc/fstab` uses the UUID with `nofail`; check `lsblk` and `sudo mount -a`.
- **Presigned photo links stop working** - they are signed with the lab role's temporary credentials and die when the session ends.
- **Web shows 503 on `/health`** - database is down: `docker compose ps`, `docker compose logs db`.

## 3. Operations and tests
- `./scripts/aws-ops.sh all` - EC2, EBS, snapshot and S3 inspection via the AWS CLI (needs `INSTANCE_ID`, `BUCKET`).
- `./scripts/ebs-snapshot-restore.sh snapshot <vol-id>` / `restore <snap-id> <az>` - backup and recovery.
- `./scripts/measure-image.sh` - measured comparison of naive vs optimized image (size, rebuild time, non-root check).
- Full test matrix (T1-T8) with expected results: `docs/TEST_LOG.md`.

Docker quality improvements implemented: (1) multi-stage build on `python:3.12-slim` (build tooling stays out of the final image),
(2) non-root user (uid 10001), plus dependency-layer caching and health-based startup (`depends_on: service_healthy`).

## 4. Teardown (do this after every demo or when the project ends)
```bash
docker compose down                         # keeps data
BUCKET=<bucket> ./scripts/cleanup.sh --yes  # terminates instance, deletes volumes, snapshots, network, empties+deletes bucket
```
Then check the console for running instances, volumes, snapshots and Elastic IPs, and watch the Learner Lab credit.

## 5. Known MVP limits (document these in the report)
Single instance and single AZ (no high availability); no HTTPS (plain HTTP on 8000); no CSRF tokens; one shared staff password
instead of per-user accounts; database backups are EBS snapshots only.

## AI-assistance declaration
Generative-AI assistance used for the initial scaffold of this repository must be declared in the final report and every team
member must understand and be able to explain all of it (see course rules, section 11).
