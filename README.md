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

---

## 6. Project Bonus: AI Agent & Remote MCP Server

This extension adds an **LLM-powered AI Agent** (`app/agent.py`, UI at `/assistant`), a **remote Streamable HTTP MCP Server** (`mcp_server/server.py`), and a **Caddy HTTPS reverse proxy** (`Caddyfile`) on port **443**, while keeping the core Lost & Found portal independent.

### Architecture Summary
- **`caddy` container (`443`, `80`):** Terminates TLS with an automatic Let's Encrypt certificate for `MCP_DOMAIN` (`<EC2-IP-with-dashes>.sslip.io`) and proxies `/mcp*` to `mcp:8080` and `/*` to `web:8000`.
- **`mcp` container (internal only, no published ports):** Exposes `/mcp` over Streamable HTTP, authenticates every request with `Authorization: Bearer <token>`, maps each token to a user/role (`student`, `staff`, `readonly`), validates inputs, and calls `web:8000/api/items*` (never connects to PostgreSQL directly).
- **`web` container (`/assistant`):** Runs an LLM tool-calling loop that connects to `http://mcp:8080/mcp`, discovers tools dynamically via `session.list_tools()`, and chains tool calls to complete multi-step tasks.

### MCP Tools Exposed
| Tool Name | Type | Description | Typed Input Schema | Access Scope |
|---|---|---|---|---|
| `search_items` | Read | Search lost & found reports by keyword, category, building, or status. | `query: str`, `category: str`, `building: str`, `status: str` | All valid tokens (contact masked unless owner/staff) |
| `get_item_details` | Read | Fetch full details for a single item by ID. | `item_id: int (>= 1)` | All valid tokens (contact masked unless owner/staff) |
| `report_item` | Write | Create a new lost or found item report owned by the caller. | `title: str (3..120)`, `category: Enum`, `building: Enum`, `status: "lost"\|"found"`, `contact: str (3..120)`, `description: str` | `student`, `staff` (denied for `readonly`) |
| `update_item_status` | Write | Update an item's status (`lost`, `found`, `claimed`). | `item_id: int (>= 1)`, `status: "lost"\|"found"\|"claimed"`, `claimed_by: str` | `student` (own items, `lost`/`found` only); `staff` (any item, including `claimed`) |

### Environment Variables & Token Setup
Generate strong random tokens (never commit `.env`):
```bash
openssl rand -hex 24   # run once per token: INTERNAL_API_SECRET, MCP_STUDENT_TOKEN, MCP_STAFF_TOKEN, MCP_READONLY_TOKEN
```
Set these in `.env` (see `.env.example`):
- `MCP_DOMAIN`: e.g. `100-27-15-91.sslip.io` (replace dots in your EC2 Public IP with dashes + `.sslip.io`).
- `INTERNAL_API_SECRET`: shared secret between `mcp` and `web` internal APIs.
- `MCP_STUDENT_TOKEN`, `MCP_STAFF_TOKEN`, `MCP_READONLY_TOKEN`: role-scoped Bearer tokens.
- `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`: e.g. Groq (`https://api.groq.com/openai/v1`, `llama-3.3-70b-versatile`) or Gemini OpenAI endpoint.

### Deploy on AWS EC2 (HTTPS Port 443)
1. Open ports **443** and **80** (for Let's Encrypt HTTP-01 challenge) on your EC2 Security Group `lf-app-sg`:
   ```bash
   aws ec2 authorize-security-group-ingress --group-id sg-0ec81c3745a7c8b33 --protocol tcp --port 443 --cidr 0.0.0.0/0
   aws ec2 authorize-security-group-ingress --group-id sg-0ec81c3745a7c8b33 --protocol tcp --port 80 --cidr 0.0.0.0/0
   ```
2. On EC2, set `MCP_DOMAIN=<EC2_PUBLIC_IP_WITH_DASHES>.sslip.io` in `.env` and start the stack:
   ```bash
   docker compose up -d --build
   ```
3. Verify HTTPS + auth rejection (`401`) and valid MCP endpoint:
   ```bash
   # Missing/invalid token MUST return HTTP 401
   curl -i -X POST "https://${MCP_DOMAIN}/mcp" -H "Content-Type: application/json" -d '{}'
   ```

### Client 1: Application AI Agent
Open `https://<MCP_DOMAIN>/assistant` (or `http://<EC2-IP>:8000/assistant`), click **Load multi-step example**, and click **Run AI Agent**. The trace panel displays the tools discovered at runtime (`search_items`, `get_item_details`, `report_item`, `update_item_status`) and each chained tool call.

### Client 2: Claude (Custom Connector)
1. In Claude settings, go to **Connectors → Add custom connector**.
2. Name: `AIU Lost & Found`
3. Remote MCP Server URL: `https://<MCP_DOMAIN>/mcp`
4. Authentication / Headers: add header `Authorization` with value `Bearer <your MCP_STUDENT_TOKEN or MCP_STAFF_TOKEN>`.
5. Enable the connector in a new chat and ask Claude to search items or report an item.

### Client 3: OpenAI Codex (MCP Client)
Export your token in your shell (never write the raw token inside `config.toml`):
```bash
export AIU_LOSTFOUND_MCP_TOKEN="your-mcp-token-here"
```
Add to `~/.codex/config.toml`:
```toml
[mcp_servers.aiu_lost_found]
url = "https://your-ec2-ip-with-dashes.sslip.io/mcp"
bearer_token_env_var = "AIU_LOSTFOUND_MCP_TOKEN"
```
Start Codex, run `/mcp` to confirm `aiu_lost_found` is connected and its 4 tools are listed, then ask Codex to search or report an item.

### Security Design Notes
- **Only `/mcp` is a public data path.** Caddy returns `404` for `/api*`; the JSON API is reachable only on the internal Compose network by the `mcp` container.
- **Actor headers are trusted only with the internal secret.** `web` accepts `X-Actor-User` / `X-Actor-Role` only when `X-Internal-Secret` matches `INTERNAL_API_SECRET`; otherwise the caller is `public` (contacts redacted) and write endpoints return `401`. `INTERNAL_API_SECRET` is required by `compose.yaml`.
- **Port 8000:** kept for the core project tests (T1/T6a). For the bonus deployment, remove the `8000` inbound rule from `lf-app-sg` so only `443`/`80` (+ SSH from your `/32`) are open:
  ```bash
  aws ec2 revoke-security-group-ingress --group-id sg-0ec81c3745a7c8b33 --protocol tcp --port 8000 --cidr 0.0.0.0/0
  ```
- **Known limitation (per-user scope):** each MCP token maps to one identity (`student-user`, `staff-security`, `demo-reader`). External clients (Claude, Codex) should each get their own token. The in-app `/assistant` uses the student token for all non-staff visitors (the core portal has no student login), so those visitors share the `student-user` identity; staff sessions use the staff token. A production version would issue a token per logged-in user.

### Troubleshooting Notes
- **Caddy certificate fails:** Ensure port `80` and `443` are open in `lf-app-sg` and `MCP_DOMAIN` matches your current EC2 Public IP (`curl -s https://checkip.amazonaws.com` with dots replaced by dashes + `.sslip.io`).
- **Claude fails to connect:** Verify URL uses `https://` on standard port `443` with `/mcp` path, and `Authorization: Bearer <token>` has no extra quotes or spaces.
- **401 Unauthorized:** Confirm the Bearer token matches `MCP_STUDENT_TOKEN`, `MCP_STAFF_TOKEN`, or `MCP_READONLY_TOKEN` in `.env`.
