# פריסת PortfolioPilot על k3s

המסמך הזה הוא רשימת עבודה, לא manifests מוכנים. את ה-YAML אתה כותב בעצמך. כאן יש מה כל object צריך, למה, ובאיזה סדר כדאי לבנות.

ההנחה: שרת VPS אחד עם k3s (מגיע עם Traefik ו-local-path storage), PortfolioPilot ב-namespace משלו (`portfoliopilot`), ו-PokerNight ב-namespace אחר על אותו cluster. הכנת השרת עצמו (hardening, firewall, התקנת k3s) נמצאת בערוץ creating-a-vps ולא כאן.

## מה כבר מוכן באפליקציה

- **Images:** כל push ל-`main` בונה את שני ה-images ומעלה ל-GHCR (`.github/workflows/images.yml`):
  `ghcr.io/idanrodri17/portfoliopilot-backend:<sha>` ו-`ghcr.io/idanrodri17/portfoliopilot-frontend:<sha>`, וגם `latest`. ב-cluster תמיד תשתמש ב-tag של ה-sha, לא ב-`latest`, כדי שתדע בדיוק מה רץ ותוכל לחזור אחורה.
- **Probes:** backend `GET /api/health` (התהליך חי), backend `GET /api/ready` (מחזיר 503 כש-Postgres לא עונה), frontend `GET /healthz` (לא צריך session ולא פונה ל-backend).
- **Migrations כ-Job:** `python -m app.jobs migrate` יוצר טבלאות, מוסיף עמודות חסרות ומכין את הטבלאות של LangGraph (store + checkpointer). אפשר להריץ אותו כמה פעמים, הוא לא משנה כלום בפעם השנייה.
- **Jobs מתוזמנים כ-CronJob:** `python -m app.jobs list` מציג את ששת ה-jobs, ו-`python -m app.jobs <name>` מריץ אחד פעם אחת. יוצא עם קוד שגיאה אם משהו נכשל.
- **שני מתגים:** `SCHEDULER_ENABLED=false` מכבה את ה-scheduler שבתוך ה-backend, ו-`MIGRATE_ON_STARTUP=false` מכבה את ה-migrate בעליית ה-pod. ברירת המחדל של שניהם היא `true`, אז `docker compose` המקומי ממשיך לעבוד כרגיל.
- **הגנות production:** עם `APP_ENV=production` ה-backend מסתיר את `/docs` ולא עולה אם `AUTH_SECRET` קצר מ-32 תווים, אם הסיסמה ל-DB היא סיסמת ה-dev, אם `CORS_ORIGINS=*` או אם כתובת האפליקציה ב-`http://`. התחברות נחסמת (429) אחרי 5 ניסיונות כושלים למייל או 20 לכתובת IP בתוך 15 דקות.
- **יצירת משתמשים:** `python -m app.tools.create_user` במקום SQL ידני.

נבדק מקומית ב-Docker מול `pgvector/pgvector:pg16`: migrate, עליית backend ב-production, create_user, login עם 429 אחרי 5 ניסיונות, `/api/ready` שמחזיר 503 כש-Postgres למטה, וריצה של כל ה-jobs. **לא** נבדק על k3s אמיתי.

## סדר מומלץ

1. Namespace
2. Secrets (backend, frontend, postgres)
3. Postgres: StatefulSet + PVC + headless Service
4. Job של migrate
5. Backend: ConfigMap + Deployment + Service
6. Frontend: Deployment + Service
7. cert-manager + ClusterIssuer (קודם staging)
8. Ingress / IngressRoute של Traefik + Middleware ל-`/backend`
9. יצירת משתמשים, בדיקה בדפדפן, VAPID keys ל-push
10. CronJob לגיבוי, ואז בדיקת restore
11. (אופציונלי, אחר כך) העברת ה-jobs ל-CronJobs

הסיבה לסדר: כל שלב תלוי בקודמו, ואחרי כל שלב יש משהו שאפשר לבדוק עם `kubectl` לפני שממשיכים. עד שלב 6 אפשר לבדוק הכול עם `kubectl port-forward` בלי דומיין בכלל.

## 1. Namespace

`portfoliopilot`. שווה להוסיף `ResourceQuota` קטן כדי ש-PortfolioPilot ו-PokerNight לא יחנקו אחד את השני על שרת של 8GB. זה גם תרגול טוב ל-CKA.

## 2. Secrets

שלושה Secrets, נוצרים מקבצים ולא נכנסים ל-git:

| Secret | מאיפה | מי קורא |
|---|---|---|
| `backend-secrets` | `deploy/k8s/backend.env.example` | backend, migrate Job, CronJobs |
| `frontend-secrets` | `deploy/k8s/frontend.env.example` | frontend |
| `postgres-secrets` | `POSTGRES_PASSWORD` בלבד | Postgres, backup CronJob |

```bash
kubectl -n portfoliopilot create secret generic backend-secrets --from-env-file=backend.env
```

- `AUTH_SECRET` חייב להיות **זהה** ב-backend וב-frontend. ה-frontend חותם איתו את ה-token, וה-backend בודק אותו.
- הסיסמה ב-`DATABASE_URL` חייבת להיות זהה ל-`POSTGRES_PASSWORD`.
- Secret ב-Kubernetes הוא base64, לא הצפנה. על שרת אחד שרק אתה ניגש אליו זה בסדר. אם תרצה לשים secrets ב-git בהמשך, זה המקום ל-Sealed Secrets או SOPS (נושא טוב לפוסט).
- שמור עותק של הערכים במנהל הסיסמאות שלך.

## 3. Postgres

**Image:** `pgvector/pgvector:pg16`. חייב pgvector, כי ה-store של LangGraph יוצר `CREATE EXTENSION vector`. Postgres רגיל ייכשל ב-migrate.

**StatefulSet, replicas 1:**
- `volumeClaimTemplates` עם PVC של ~5Gi, ה-storageClass של k3s הוא `local-path`. שים לב: local-path שומר את המידע על הדיסק של השרת (`/var/lib/rancher/k3s/storage/...`). אם השרת נמחק, המידע איתו. לכן הגיבוי בשלב 10 הוא לא אופציונלי.
- env: `POSTGRES_USER=portfoliopilot`, `POSTGRES_DB=portfoliopilot`, `POSTGRES_PASSWORD` מה-Secret, ו-`PGDATA=/var/lib/postgresql/data/pgdata` (תיקייה בתוך ה-mount, כדי ש-`initdb` לא ייתקע על תיקייה שאינה ריקה).
- port 5432.
- probes: `pg_isready -U portfoliopilot` ב-exec, גם ל-readiness וגם ל-liveness (עם `initialDelaySeconds` נדיב).
- resources: נמדד מקומית ~40MiB בלי עומס. requests 128Mi / limits 512Mi זה מקום טוב להתחיל.

**Service:** headless (`clusterIP: None`) בשם `postgres`. השם הזה הוא ה-host ב-`DATABASE_URL`.

**אלטרנטיבות שכדאי להכיר:**
- Postgres מנוהל (Neon, Supabase וכו'): אין גיבויים לנהל, אבל המידע הפיננסי של המשפחה יושב אצל ספק נוסף, ויש latency מהשרת.
- Postgres ישירות על השרת, מחוץ ל-k3s: פשוט, אבל מפספס את התרגול של StatefulSet.
- Operator כמו CloudNativePG: גיבויים ו-failover מובנים. מעניין ל-portfolio, כבד מדי לשלב הראשון.

ההמלצה שלי: StatefulSet. זה בדיוק מה ש-CKA בודק, וזה מספיק למשפחה.

## 4. Job של migrate

- אותו image של ה-backend, `command: ["python", "-m", "app.jobs", "migrate"]`.
- `envFrom` של `backend-secrets` וה-ConfigMap של ה-backend.
- `backoffLimit: 2`, `ttlSecondsAfterFinished` כדי שלא יצטברו Jobs ישנים.
- מריצים אותו לפני כל עדכון של ה-backend. ה-Job immutable, אז בכל פעם מוחקים ויוצרים מחדש (או נותנים שם עם ה-sha).
- אלטרנטיבה: `initContainer` ב-Deployment של ה-backend עם אותה פקודה. פשוט יותר, ועם replicas 1 אין בעיה של כמה pods שמריצים migrate יחד.
- כשמשתמשים באחד מהם, שים `MIGRATE_ON_STARTUP=false` ב-ConfigMap של ה-backend.

## 5. Backend

**ConfigMap (ערכים שאינם סודיים):**

| משתנה | ערך |
|---|---|
| `APP_ENV` | `production` |
| `PUBLIC_APP_BASE_URL` | `https://<הדומיין>` (חובה https) |
| `CORS_ORIGINS` | `https://<הדומיין>` |
| `MIGRATE_ON_STARTUP` | `false` (אם יש Job או initContainer) |
| `SCHEDULER_ENABLED` | `true` להתחלה (ראה שלב 11) |
| `DUE_CHECK_INTERVAL_MINUTES` | `10` |
| `OPENAI_MODEL_SYNTHESIZER` | אופציונלי, ברירת המחדל `gpt-4o` |
| `LANGFUSE_BASE_URL` | אופציונלי |

**Deployment:**
- **`replicas: 1` ו-`strategy: Recreate`.** זה החלק החשוב במסמך. ה-scheduler רץ בתוך התהליך, וגם המונה של ניסיונות ההתחברות נשמר בזיכרון. עם 2 replicas, או עם RollingUpdate שמחזיק רגע שני pods, כל job ירוץ פעמיים (ה-dedupe ימנע שליחה כפולה ברוב המקרים, אבל לא כדאי לסמוך על זה) ומגבלת ההתחברות תתחלק בין ה-pods. Recreate אומר כמה שניות של downtime בכל עדכון, וזה בסדר לאפליקציה משפחתית.
- image: `ghcr.io/idanrodri17/portfoliopilot-backend:<sha>`.
- port: 8000 (uvicorn, process אחד).
- `envFrom`: `backend-secrets` + ה-ConfigMap.
- probes:
  - `startupProbe` על `/api/health`, עם `failureThreshold` שנותן ~60 שניות. בעלייה ה-backend פותח connection pools ל-Postgres ומכין את ה-store.
  - `readinessProbe` על `/api/ready`.
  - `livenessProbe` על `/api/health`. **לא** על `/api/ready`: אם Postgres נופל, אתה לא רוצה ש-Kubernetes יאתחל את ה-backend בלולאה, רק שיפסיק לשלוח אליו תנועה.
- resources: נמדד ~190MiB בלי עומס. יצירת דוח (LangGraph + LLM) מוסיפה. requests 256Mi / 200m, limits 768Mi. אחרי שבוע תסתכל ב-`kubectl top` ותתקן.
- securityContext: ה-image כבר רץ כמשתמש `app` (לא root). אפשר להוסיף `runAsNonRoot: true` ו-`allowPrivilegeEscalation: false`. את `readOnlyRootFilesystem` לא בדקתי, נסה ותראה אם משהו נשבר.

**Service:** ClusterIP בשם `backend`, port 8000.

## 6. Frontend

**Deployment:**
- image: `ghcr.io/idanrodri17/portfoliopilot-frontend:<sha>`.
- port: 3000.
- env:
  - `AUTH_SECRET` מ-`frontend-secrets`.
  - `AUTH_TRUST_HOST=true` (NextAuth מאחורי proxy).
  - `INTERNAL_API_BASE_URL=http://backend:8000`. ה-login של NextAuth רץ בצד השרת ופונה ל-backend בכתובת הפנימית של ה-cluster, לא דרך האינטרנט.
  - `NEXT_PUBLIC_API_BASE_URL` כבר "אפוי" ב-image (`/backend`), אין מה להגדיר.
- probes: readiness ו-liveness על `/healthz`.
- resources: נמדד ~50MiB בלי עומס. requests 128Mi / 100m, limits 384Mi.
- ה-frontend stateless: אפשר `replicas: 2` עם RollingUpdate. על שרת אחד זה לא נותן זמינות אמיתית, אבל זה תרגול טוב של rollout בלי downtime.

**Service:** ClusterIP בשם `frontend`, port 3000.

## 7. cert-manager

- התקנה עם Helm או עם ה-manifest הרשמי.
- שני `ClusterIssuer`: `letsencrypt-staging` ו-`letsencrypt-prod`, עם HTTP-01 solver דרך ה-ingress class `traefik`. מתחילים ב-staging: ל-prod יש rate limits, וטעות ב-DNS בשלב הזה יכולה לחסום אותך לכמה שעות.
- צריך דומיין עם A record שמצביע על ה-IP של השרת **לפני** שמבקשים certificate. פורט 80 חייב להיות פתוח ב-firewall בשביל ה-challenge.
- את ה-email ל-ACME שמים ב-ClusterIssuer.

## 8. Ingress (Traefik)

על דומיין אחד, שני נתיבים:

| נתיב | לאן | הערה |
|---|---|---|
| `/backend/...` | Service `backend:8000` | Middleware מסוג `StripPrefix` שמוריד את `/backend` |
| `/` | Service `frontend:3000` | |

- TLS: annotation של cert-manager (`cert-manager.io/cluster-issuer`) ו-`tls.secretName`.
- הפניה מ-http ל-https: Middleware מסוג `RedirectScheme`, או הגדרה ב-entrypoint של Traefik.
- **לחסום מבחוץ:** `/backend/api/auth/verify` ו-`/backend/api/run-due-deliveries`. ה-frontend פונה ל-verify בכתובת הפנימית, אז החסימה לא שוברת את ה-login. כל עוד verify פתוח מבחוץ, אפשר לנסות סיסמאות ישירות מולו ולזייף את ה-header של ה-IP. המגבלה לפי מייל עדיין עובדת, אבל המגבלה לפי IP לא. ב-Ingress רגיל אין "deny", אז הדרך הנוחה היא `IngressRoute` של Traefik עם rule כמו ``PathPrefix(`/backend`) && !Path(`/backend/api/auth/verify`)``. זה גם היכרות טובה עם ה-CRDs של Traefik.
- **ה-IP האמיתי של הלקוח:** ב-k3s ה-Service של Traefik עובר דרך ServiceLB, וברירת המחדל (`externalTrafficPolicy: Cluster`) מחליפה את ה-IP של המשתמש ב-IP של ה-node. התוצאה: כל המשתמשים נראים כאותה כתובת, ו-20 ניסיונות כושלים של מישהו אחד חוסמים את כולם ל-15 דקות. הפתרון: `HelmChartConfig` ל-Traefik ב-`kube-system` עם `service.spec.externalTrafficPolicy: Local`. בדוק אחר כך בלוג של ה-frontend שרואים IP חיצוני.
- SSE: יצירת דוח מוזרמת ב-EventSource. Traefik לא עושה buffering כברירת מחדל, אז זה אמור לעבוד. אם הדוח נתקע באמצע, זה המקום הראשון לבדוק.

## 9. אחרי שהאתר עולה

- **משתמשים:**
  ```bash
  kubectl -n portfoliopilot exec -it deploy/backend -- \
    python -m app.tools.create_user --id idan --name "Idan" --email you@example.com
  ```
  הסיסמה נשאלת פעמיים ולא נשמרת ב-history. `--reset-password` מאפס סיסמה. רביד והאחים נכנסים כמו היום, עם קוד הזמנה למשק הבית.
- **Web push:** רק אחרי שיש HTTPS.
  ```bash
  kubectl -n portfoliopilot exec deploy/backend -- python -m app.tools.push_sender genkeys
  ```
  מכניסים את שלוש השורות ל-`backend.env`, יוצרים מחדש את ה-Secret, ו-`kubectl rollout restart deploy/backend`. אל תחליף אותם אחר כך: זה מנתק את כל המכשירים שנרשמו.
- **Telegram:** בוט נפרד ל-production. החיבור קורא את ה-updates של הבוט, ו-stack ה-dev על הלפטופ עם אותו בוט עלול "לגנוב" את הקודים.
- **Email (Resend):** `onboarding@resend.dev` שולח רק לבעל החשבון ב-Resend. כדי לשלוח לבני משפחה צריך לאמת דומיין ב-Resend.
- **בדיקה:** `curl https://<הדומיין>/backend/api/health`, login בדפדפן, ובדיקה ש-`https://<הדומיין>/backend/docs` מחזיר 404.

## 10. גיבוי

- **CronJob** פעם ביום (למשל `30 2 * * *`, ו-`timeZone: Asia/Jerusalem`).
- שלב 1: `pg_dump -Fc` מ-image של postgres (אותה גרסה, 16) לתוך `emptyDir`. מתחבר ל-`postgres` עם הסיסמה מ-`postgres-secrets`.
- שלב 2: `rclone copy` מ-image של `rclone/rclone` ל-remote מסוג **crypt**, כך שהקובץ מוצפן לפני שהוא יוצא מהשרת. ה-`rclone.conf` נשמר כ-Secret ומוצמד כ-volume.
- הדרך הנוחה לחבר את שני השלבים: pg_dump ב-`initContainer` ו-rclone ב-container הראשי, עם `emptyDir` משותף.
- שמירה: `rclone delete --min-age 60d` על ה-remote.
- `concurrencyPolicy: Forbid`, `backoffLimit: 1`, `successfulJobsHistoryLimit: 3`.
- **Restore:** `rclone copy` של הקובץ חזרה, `kubectl cp` או pod זמני, ואז `pg_restore --clean --if-exists -d portfoliopilot`. גיבוי שלא בדקת שאפשר לשחזר ממנו הוא לא גיבוי. תעשה restore פעם אחת ל-namespace נפרד ותבדוק שהמידע שם.
- ה-remote עצמו (Backblaze B2, Google Drive וכו') הוא החלטה שלך. אני לא פתחתי שום חשבון.

## 11. Jobs מתוזמנים כ-CronJobs (אחר כך)

כרגע ה-scheduler רץ בתוך ה-backend וזה עובד. ההעברה ל-CronJobs היא שדרוג, לא חובה:

| CronJob | פקודה | לוח זמנים |
|---|---|---|
| deliveries | `python -m app.jobs deliveries` | `*/10 * * * *` |
| alerts | `python -m app.jobs alerts` | `*/10 * * * *` |
| finance-reminders | `python -m app.jobs finance-reminders` | `*/10 * * * *` |
| fund-returns | `python -m app.jobs fund-returns` | `0 */6 * * *` |
| child-fund-compare | `python -m app.jobs child-fund-compare` | `5 */6 * * *` |
| fund-fees | `python -m app.jobs fund-fees` | `10 */6 * * *` |

- `concurrencyPolicy: Forbid`, `startingDeadlineSeconds: 300`, `backoffLimit: 0` (ה-job ירוץ שוב בעוד 10 דקות בכל מקרה).
- אותו image, אותם `envFrom` כמו ה-backend.
- כל ריצה מעלה Python שלם ופותחת connections, בערך 200MiB לכמה שניות. שלושה CronJobs כל 10 דקות זה עומס קטן, אבל הוא קיים. אפשר לאחד את שלושת ה-10-דקות ל-CronJob אחד שמריץ את שלושתם ברצף.
- **רק אחרי** שה-CronJobs רצים ומצליחים, שים `SCHEDULER_ENABLED=false` ב-backend. אם תכבה אותו קודם, שום תזכורת לא תישלח.
- מה מרוויחים: ה-backend יכול לעבור ל-RollingUpdate, ויש היסטוריה של כל ריצה ב-`kubectl get jobs`. המגבלה של replicas 1 עדיין נשארת בגלל המונה של ההתחברות.

## משיכת images מ-GHCR

ה-packages ב-GHCR נוצרים כ-private כברירת מחדל, גם כשה-repo public. שתי אפשרויות:
- להפוך את שני ה-packages ל-public (Package settings ב-GitHub). פשוט, וה-image לא מכיל סודות.
- להשאיר private וליצור `imagePullSecret` מסוג `docker-registry` עם PAT שיש לו רק `read:packages`, ולהפנות אליו ב-ServiceAccount `default` של ה-namespace.

## עדכון גרסה

1. merge ל-`main`, ה-workflow בונה images עם ה-sha.
2. מריצים את ה-Job של migrate עם ה-sha החדש.
3. `kubectl set image` (או עדכון ה-YAML) ל-backend ול-frontend.
4. `kubectl rollout status`, ואם משהו שבור: `kubectl rollout undo`.

בהמשך זה מועמד טבעי ל-GitOps (Argo CD או Flux), אבל רק אחרי שעשית את זה ידנית כמה פעמים ואתה מבין כל שלב.

## החלטות שנשארו אצלך

- דומיין (ואיזה subdomain).
- GHCR: packages public או imagePullSecret.
- Postgres בתוך ה-cluster או מנוהל.
- איפה שומרים גיבויים (ה-remote של rclone).
- בוט Telegram נפרד ל-production.
- דומיין מאומת ב-Resend אם רוצים מיילים למשפחה.

## תרגול CKA על kind (מקומית, לא על השרת)

אותם manifests עובדים גם ב-kind, אז אפשר לשבור דברים בלי לסכן את המידע של המשפחה:
- למחוק את ה-pod של Postgres ולראות שה-StatefulSet מחזיר אותו עם אותו PVC.
- לשבור את הסיסמה ב-Secret ולמצוא את התקלה מה-events ומה-logs.
- `livenessProbe` על `/api/ready` ואז לעצור את Postgres: לראות את לולאת ה-restarts ולהבין למה זה רעיון רע.
- limits נמוכים מדי ל-backend ולזהות `OOMKilled`.
- NetworkPolicy שמאפשרת ל-Postgres לקבל connections רק מה-backend ומה-Jobs.
- `kubectl drain` ל-node ב-kind עם כמה nodes.

## לפוסט בלינקדאין

מה שמעניין לספר, מעבר ל"העליתי אפליקציה":
- למה replicas 1 ו-Recreate, ואיך הוצאתי את ה-scheduler ל-CronJobs.
- ההבדל בין liveness ל-readiness, עם הדוגמה של Postgres שנופל.
- הבעיה של ה-IP האמיתי מאחורי ServiceLB של k3s ואיך זה משפיע על rate limiting.
- גיבוי מוצפן off-site ובדיקת restore.
