# Chuyển LexiLingo sang server mới

Ba script làm toàn bộ việc này. Bản sao trên Mac là nguồn, nên server cũ hỏng hẳn vẫn dựng lại được:

| Script | Chạy ở đâu | Làm gì |
|---|---|---|
| `scripts/pull-backups-to-mac.sh` | Mac (LaunchAgent 4 lần/ngày) | Kéo về `~/Backups/lexilingo` mọi thứ server mới cần |
| `scripts/server-host-lxd.sh` | Máy chủ mới, nếu dùng LXD như `ovh-vps` | LXD, pool btrfs, `lxdbr0` 10.77.0.1/24, profile, container `lexilingo`, Docker, tường lửa |
| `scripts/server-push.sh` | Mac | Đẩy bộ backup mới nhất đã kiểm checksum, file, trạng thái và `server-setup.sh` lên máy mới |
| `scripts/server-setup.sh` | Máy mới (root) | Cài gói, checkout, env, dữ liệu, unit, khôi phục DB, chạy stack, bật timer |

## Server mới cần những gì (khảo sát prod ngày 2026-12-27)

| Thứ | Trên prod | Trong git? | Mang sang bằng |
|---|---|---|---|
| Postgres, MongoDB | volume `lexilingo_postgres_data`, `lexilingo_mongodb_data` | không | bản dump hằng giờ (`backups/`) → `restore-prod.sh` |
| `.env.production`, `.env.production.secrets` | `/opt/lexilingo/` (96 và 27 khoá) | không (`.gitignore`) | `server-state/checkout/` |
| Firebase service account | `backend-service/firebase-service-account.json` | không | `server-state/checkout/` |
| `backend-service/.env`, `ai-service/.env` | checkout | không | `server-state/checkout/` (compose không đọc; giữ để đối chiếu) |
| Media người dùng tải lên | `backend-service/data/media` (~308 MB) | không | `files/media/` |
| JSON nhập liệu của backend | `backend-service/data/*.json` | không | `files/backend-data/` |
| `ai-service/data` (Kuzu, cache, eval_cards, KG phụ) | checkout, bind mount | một phần | `files/ai-service-data/`, file đã track lấy lại từ git |
| Tag image đang chạy, commit đã deploy | `/var/lib/lexilingo/auto-deploy/` | không | `server-state/var-lib-lexilingo/` |
| Khoá WARP + `wireproxy` (phụ đề YouTube) | `/var/lib/lexilingo/warp` | không | như trên |
| Kho văn bản tham chiếu của worker | `/var/lib/lexilingo/reference-content` | không | như trên |
| Webhook cảnh báo dung lượng | `/etc/lexilingo-alerts/capacity-watch.env` | không | `server-state/etc-lexilingo-alerts/` |
| Snapshot ETL đã ghim (CMUdict, OEWN) | volume `lexilingo_content_etl_data` (~340 MB) | không | dựng lại: `server-setup.sh` chạy `content_etl.cli sync` theo ref và sha256 đã ghim trong env; `PULL_VOLUMES=1` để chép thẳng |
| Cache model (Whisper, Piper, HF) | volume `lexilingo_ai_models` (~920 MB) | không | ai-service tự tải lại; `PULL_VOLUMES=1` để chép thẳng |
| Lịch sử env, bản dump khoá học trước khi sửa | `/opt/lexilingo/.deploy/` | không | `server-state/checkout/.deploy/` |
| Chủ sở hữu và quyền từng file | uid 1000 cho file app đọc | không | `server-state/ownership.txt`, áp lại khi setup |
| Unit systemd | `/etc/systemd/system/lexilingo-*` | có, `deploy/systemd/` (cả `warp-proxy` và drop-in) | `server-push.sh` mang theo |
| Vhost rìa + chứng chỉ Cloudflare Origin | máy chủ: `~/workplace/gateway/conf.d/lexilingo/` | không | `server-state/host/edge-vhost/` |
| Luật DOCKER-USER cho `lxdbr0` | máy chủ: `lxd-docker-fw.service` | có, `deploy/host/` | `server-host-lxd.sh` |
| Cấu hình container LXD | `lxc config show lexilingo --expanded` | profile ở `deploy/lxd/` | `server-state/host/lxc-config.yaml` để đối chiếu |

Cố ý không mang: Redis (cache, `allkeys-lru`), dữ liệu Prometheus/Grafana (đồ thị, dashboard đã provision từ git), log, các bản dump cũ trong `backups/` (Mac giữ đủ), ghi chú trong `/root`.

## 1. Giữ bản sao trên Mac đầy đủ

```bash
scripts/pull-backups-to-mac.sh             # kéo ngay
scripts/pull-backups-to-mac.sh --install   # cài lại LaunchAgent sau khi script đổi
cat ~/Backups/lexilingo/LAST_RUN           # status=ok mới tin được
```

Đường từ Mac tới `ovh-vps` đo được khoảng 20 KB/s (2026-12-27), nên hai volume trên mặc định không kéo về. Chỉ bật `PULL_VOLUMES=1` khi đường truyền nhanh.

Mỗi lần kéo lấy bản dump DB trước rồi mới tới `server-state/`. Chỉ thiếu cặp `.env.production*` hoặc `/var/lib/lexilingo` mới làm lần kéo thất bại; thiếu file khác (vhost, `ai-service/.env`, …) chỉ ghi `WARNING` vào log. Lịch sử trong `server-state-history/` được giữ `KEEP_DAYS` ngày.

Thư mục `server-state/` chứa secrets: quyền 700, không đưa vào git, iCloud hay ổ dùng chung. Một file đổi giữa hai lần kéo thì bản cũ nằm ở `server-state-history/<giờ UTC>/`.

## 2. Chuẩn bị máy mới

- VPS thường (Ubuntu 24.04): không cần làm gì. `server-setup.sh` tự cài Docker.
- Máy chủ dùng chung theo kiểu `ovh-vps`: trên máy chủ, `sudo scripts/server-host-lxd.sh 60GiB`, rồi cấu hình proxy rìa theo `PROXY_DNS_SETUP.md`. Vhost và chứng chỉ cũ nằm ở `/root/lexilingo-restore-host/edge-vhost` sau bước 3.
- Người dùng ssh cần sudo không mật khẩu. Thêm host vào `~/.ssh/config` trên Mac.

## 3. Diễn tập trong khi server cũ vẫn phục vụ

```bash
scripts/pull-backups-to-mac.sh
scripts/server-push.sh <host> [--lxd lexilingo]
# trên máy mới, root (LXD: lxc exec lexilingo -- bash ...):
bash /root/lexilingo-restore/server-setup.sh --rehearsal
```

`--rehearsal` không chạy hai worker (reminder và long), vì chúng gửi mail và push cho học viên thật. Nó cũng không bật timer backup hay auto-deploy. Smoke test chạy với `http://127.0.0.1`. Kiểm tra thêm: đăng nhập bằng tài khoản test qua IP mới (sửa `/etc/hosts` trên Mac), xem Ops Center. Máy đứng sau proxy rìa chỉ nhận IP của Cloudflare nên gọi thẳng sẽ bị ngắt: thêm tạm IP của Mac vào khối `geo $lexi_from_cloudflare` của vhost trên máy mới, nạp lại nginx, và gỡ ra trước bước 4.

## 4. Chuyển thật

1. Báo trước. Trên server cũ: `systemctl stop lexilingo-auto-deploy.timer`, rồi dừng ứng dụng để không còn ghi gì: `docker compose ... stop backend-service backend-service-b backend-reminder-worker backend-long-worker ai-service`.
2. Trên server cũ: `./scripts/backup-prod.sh` (bộ cuối cùng).
3. Trên Mac: `scripts/pull-backups-to-mac.sh`, rồi `scripts/server-push.sh <host> [--lxd lexilingo]`.
4. Máy mới: `bash /root/lexilingo-restore/server-setup.sh --only restore --force-restore` nếu đã diễn tập, rồi `--only start,enable`. Máy chưa diễn tập thì chạy `server-setup.sh` không kèm tuỳ chọn.
5. Đổi bản ghi `api` trên Cloudflare (proxied, SSL Full strict) hoặc vhost rìa sang máy mới. Chạy `scripts/smoke-prod.sh`.
6. Trên Mac: đặt `SSH_HOST` / `LXD_CONTAINER` cho `pull-backups-to-mac.sh` nếu khác, rồi `--install` lại.
7. Server cũ: tắt hẳn các timer và container (`systemctl disable --now lexilingo-*.timer`). Giữ máy vài ngày để quay lại.

8. Hai bước `server-setup.sh` không tự làm mà chỉ in ra: timer `lexilingo-host-disk` trên máy chủ VPS (lệnh ở `CAPACITY.md`), và fail2ban (`deploy/fail2ban/`). Sentinel và logrotate cho log gateway thì script đã cài.

Hai server không bao giờ được cùng chạy reminder worker, auto-deploy hay backup ghi đè lên nhau.

## Quay lại

Trước bước 5: chỉ cần chạy lại ứng dụng trên server cũ, vì nó chưa mất gì. Sau bước 5: trỏ DNS về server cũ. Mọi ghi chép trên máy mới từ lúc chuyển sẽ mất, trừ khi lấy bản backup của máy mới về và khôi phục trên máy cũ bằng `restore-prod.sh`.

## Đã diễn tập

2026-12-27, trên một box Ubuntu 24.04 cục bộ (systemd, Docker 29.1.3 / compose 2.40.3 như prod), với bộ backup thật `20261226T183114Z`. `server-push.sh` rồi `server-setup.sh --rehearsal` khôi phục 160 người dùng và 22.253 document Mongo, tạo lại user Mongo của app, áp chủ sở hữu cho 16.838 đường dẫn và dựng lại ETL đúng phiên bản prod (`…+a2`, 126.052 và 185.129 bản ghi). Stack lên healthy, smoke test 10/10, API trả khoá học thật, và chạy lại `restore` thì bị từ chối. Lần diễn tập này tìm ra hai lỗi trong `restore-prod.sh`, đã sửa và có test (`scripts/tests/test_restore_prod.sh`):

- Kiểm tra phần đầu file dump bằng `gunzip | head` dưới `pipefail` làm mọi bản dump thật bị từ chối (SIGPIPE).
- Bản sao an toàn của một DB rỗng (máy mới) nhỏ hơn mức sàn 8 KB nên quá trình khôi phục tự huỷ.

Box cục bộ cần `"storage-driver": "overlay2"` và tắt `containerd-snapshotter` do Docker lồng trong Docker Desktop. Đó là đặc thù của môi trường thử, LXD và VPS không cần.

## Những điều đã biết

- `deploy-one-shot.sh` không bao giờ build. Thiếu `image-tags.env` thì nó từ chối, nên bộ sao phải có `var-lib-lexilingo/auto-deploy/image-tags.env`.
- Image GHCR là public, không cần `docker login`.
- Bản dump MongoDB không chứa user. `server-setup.sh` tạo lại `MONGO_APP_USER` sau khi khôi phục.
- Thư mục phải là `/opt/lexilingo`, vì compose đặt tên volume theo nó (`lexilingo_*`).
- `NGINX_HTTP_PORT`, `GATEWAY_TLS`, `GATEWAY_TRUSTED_PROXY`, `TRUSTED_PROXIES` phụ thuộc vị trí máy. `server-setup.sh` in ra để xem lại; sau proxy rìa là `GATEWAY_TLS=off`.
- IP của máy mới có thể cũng bị YouTube chặn. WARP proxy chạy theo khoá đã mang sang; kiểm tra bằng `systemctl is-active lexilingo-warp-proxy`.
