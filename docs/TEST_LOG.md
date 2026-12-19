# Test log (AIU Campus Lost & Found Portal — CSE363)

Recorded on **10 Dec 2026** against live AWS Learner Lab deployment (`Account: 916561691816`, `Region: us-east-1a`, `Instance: i-0af99c45a8134e6b6`, `Public IP: 100.27.15.91`, `S3 Bucket: lf-photos-916561691816`, `EBS Volume: vol-07d0c6341ef8e4a95`).

| ID | Goal | Steps / command | Expected | Actual | P/F | Date | Evidence | 
| ----- | ----- | ----- | ----- | ----- | ----- | ----- | ----- | 
| T1 | Reachability | Browser: `http://100.27.15.91:8000`, report `Blue Charger` with photo, search for it | Item saved and listed | Item #2 (`Blue Charger`, `Electronics`, `Engineering`) saved with S3 photo and displayed on home search page | PASS | 2026-12-10 | `evidence/t1-home-and-item2.png` | 
| T2 | Container cooperation | `docker compose ps`, `docker stats --no-stream`, `curl -i http://localhost:8000/health` | Both services up, db healthy, health = ok | `lostfound-web-1` (109.5 MiB) & `lostfound-db-1` (25.82 MiB) running; `/health` returned HTTP 200 `{"db":"up","photos":"s3","status":"ok"}` | PASS | 2026-12-10 | `evidence/t2-health-and-stats.png` | 
| T3 | Persistence (container recreate) | `./tests/smoke.sh --recreate` | Record still there after `down`/`up` | `SMOKE-1796908842 wallet` persisted across `docker compose down` and `up -d` on `/mnt/ebs-data/postgres` | PASS | 2026-12-10 | `evidence/t3-smoke-recreate.png` | 
| T3b | Persistence (stop/start) | Stop + start EC2 (`i-0af99c45a8134e6b6`), verify EBS `/mnt/ebs-data` & `docker compose up -d` | Record still there; note the NEW public IP | Instance stopped cleanly on 2026-12-10 (`Stopping` confirmed); final start/IP check to be recorded on demo day | PENDING (Stopped) | 2026-12-10 | `evidence/t3b-ec2-stopped.png` | 
| T4 | Storage protection | Upload photo, `./scripts/aws-ops.sh bucket` (`get-public-access-block` + `list-object-versions`) | Public access blocked; versioning enabled; presigned URL (`X-Amz-Expires=300`) | All 4 `PublicAccessBlockConfiguration` flags = `True`; `photos/1599828d2a664fe2a40dd0952b951db4.jpeg` (`142307` B, `VersionId: hfj.Ihz7SbUcUAmw3bVX5G1.tiVZ8ef`) | PASS | 2026-12-10 | `evidence/t4-s3-block-and-versions.png` | 
| T5 | Recovery | `./scripts/ebs-snapshot-restore.sh snapshot vol-07d0c6341ef8e4a95` (then `restore` to `us-east-1a` if verifying mount) | Snapshot created; sample record present on restored volume | Snapshot `snap-03ea052dfa9d99821` created from `vol-07d0c6341ef8e4a95` | PASS (Snapshot) | 2026-12-10 | `evidence/t5-ebs-snapshot.png` | 
| T6a | Allowed path | Browser / `curl -i http://100.27.15.91:8000/health` from laptop | HTTP 200 | Portal and `/health` reachable from laptop over HTTP `:8000` | PASS | 2026-12-10 | `evidence/t1-home-and-item2.png` | 
| T6b | Blocked: DB port | `Test-NetConnection 100.27.15.91 -Port 5432` from laptop PowerShell | Timeout / refused | `TcpTestSucceeded : False` (`TimedOut`) | PASS | 2026-12-10 | `evidence/t6bc-blocked-ports.png` | 
| T6c | Blocked: SSH from other network | `Test-NetConnection 100.27.15.91 -Port 22` from laptop (non-CloudShell IP) | Timeout | `TcpTestSucceeded : False` (`TimedOut`; SSH restricted to CloudShell `/32`) | PASS | 2026-12-10 | `evidence/t6bc-blocked-ports.png` | 
| T6d | IAM allowed | On EC2 (`LabRole`): `aws s3 ls s3://lf-photos-916561691816` | Lists objects | Returned `PRE photos/` | PASS | 2026-12-10 | `evidence/t6de-iam-checks.png` | 
| T6e | IAM denied | On EC2 (`LabRole`): `aws iam create-user --user-name test-denied` | AccessDenied | `AccessDenied` for `arn:aws:sts::916561691816:assumed-role/LabRole/i-0af99c45a8134e6b6` | PASS | 2026-12-10 | `evidence/t6de-iam-checks.png` | 
| T7 | Automation | `./scripts/aws-ops.sh all` & `./scripts/measure-image.sh` | Tables for instance, volumes, snapshots, bucket; image size & build time | `aws-ops.sh` output all resource tables; `lf-optimized` = `263MB` (43.0 s) vs `lf-naive` = `1.74GB` (122.9 s), `uid=10001(app)` | PASS | 2026-12-10 | `evidence/t7-ops-and-image.png` | 
| T8 | Operational failure | `docker compose stop db` -> `curl -i http://localhost:8000/health` -> `docker compose start db && sleep 6 && curl -i http://localhost:8000/health` | 503 degraded, then 200 ok without losing data | Returned HTTP 503 `{"db":"down","status":"degraded"}`, then recovered to HTTP 200 `{"db":"up","photos":"s3","status":"ok"}` in \~6s | PASS | 2026-12-10 | `evidence/t8-db-recovery.png` | 

## Bonus tests (AI Agent & MCP) — fill in on demo day

| ID | Goal | Steps / command | Expected | Actual | P/F | Date | Evidence |
| ----- | ----- | ----- | ----- | ----- | ----- | ----- | ----- |
| B1 | Missing token rejected | `curl -i -X POST https://$MCP_DOMAIN/mcp -H "Content-Type: application/json" -d '{}'` | HTTP 401 `unauthorized` | | | | |
| B2 | Invalid token rejected | Same with `-H "Authorization: Bearer wrong"` | HTTP 401 `Invalid bearer token` | | | | |
| B3 | Internal API not public | `curl -i https://$MCP_DOMAIN/api/items -H "X-Actor-Role: staff"` | HTTP 404 (blocked by Caddy) | | | | |
| B4 | Spoofed actor ignored | `curl -s http://localhost:8000/api/items -H "X-Actor-Role: staff"` on EC2 | contacts show `[redacted - owner/staff only]` | | | | |
| B5 | Read-only token cannot write | Codex/Claude with `MCP_READONLY_TOKEN` calls `report_item` | `Permission denied: your token is read-only.` | | | | |
| B6 | App agent multi-step task | `/assistant` → multi-step example | trace shows discovered tools + ≥2 chained calls | | | | |
| B7 | Claude custom connector | Claude chat uses `search_items` / `report_item` | tool call succeeds | | | | |
| B8 | Codex MCP client | `codex` → `/mcp` lists 4 tools; ask to search | tool call succeeds | | | | |
