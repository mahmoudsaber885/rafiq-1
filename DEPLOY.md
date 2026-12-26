# نشر «رفيق» على استضافة (بدون ما اللابتوب يبقى مفتوح)

التطبيق جاهز للنشر: فيه `Dockerfile` + `requirements.txt` + حماية بباسورد + رابط ضيوف لأخوك/صاحبك + نسخة احتياطية للبيانات.

## ⚠️ قبل النشر: 3 متغيرات بيئة لازم تتحط في الاستضافة

| المتغير | إيه هو | مثال |
|---|---|---|
| `RAFIQ_ACCESS_PASSWORD` | باسورد دخولك إنت للتطبيق (إلزامي — من غيره التطبيق هيبقى مفتوح لأي حد يعرف اللينك) | باسورد طويل |
| `RAFIQ_GUEST_CODE` | كود سرّي يتحط في آخر رابط الضيوف بتاع أخوك (لو مش عايز رابط ضيوف سيبه فاضي) | `rafiq-guest-9x7k2m` |
| `RAFIQ_SECRET` | مفتاح لتوقيع الكوكيز (اختياري بس مفضّل) | نص عشوائي طويل |

- `RAFIQ_DB=/data/rafiq.db` موجود جاهز في الـ Dockerfile — لازم تعمل **Volume دائم** متوصّل على `/data` عشان البيانات ما تضيعش.
- **مفتاح Gemini وإعدادات الإيميل مش متغيرات بيئة** — متخزنين في قاعدة البيانات. لما تنشر: حمّل نسخة احتياطية من تطبيقك المحلي (تبويب الإعدادات → 🔐 الوصول والتسجيل → ⬇️ تحميل نسخة احتياطية) وارفعها في التطبيق المستضاف (⬆️ استرجاع نسخة)، أو دخّل الإعدادات تاني من تبويب الإعدادات.

## طرق النشر

### 🥇 الطريقة المختارة: Render + Neon (مجاني بالكامل، بدون بطاقة)

**الحسابات المطلوبة (كلها مجانية وبدون بطاقة):** GitHub · Neon · Render · cron-job.org · Resend (للإيميل).

#### 1) رفع الكود على GitHub
1. اعمل حساب على https://github.com/signup ثم **New repository** باسم `rafiq` واختار **Private**.
2. فك ضغط `rafiq-host.zip` وارفع الملفات كلها من **Add file → Upload files** (متـرفعش `rafiq.db` ولا أي ملف فيه مفاتيح).
   - الملفات المهمة: `server.py memory.py db.py llm.py prompts.py safety.py assessments.py guides.py report.py auth.py migrate_to_pg.py index.html login.html guest.html requirements.txt Dockerfile Procfile render.yaml`.

#### 2) قاعدة البيانات Neon
1. سجّل على https://neon.com (بـ GitHub) → **Create project** (Postgres، اختار منطقة قريبة زي Frankfurt).
2. انسخ **Connection string** — شكله: `postgresql://USER:PASS@ep-xxx.neon.tech/neondb?sslmode=require` — ده اللي هنسميه `DATABASE_URL`.

#### 3) الاستضافة Render
1. سجّل على https://render.com (بـ GitHub) → **New → Web Service** → اختار مستودع `rafiq`.
2. Runtime: **Python 3** (لو ظهر Dockerfile تلقائيًا استخدم Runtime = Python عشان يبقى أسهل):
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `uvicorn server:app --host 0.0.0.0 --port $PORT`
   - Instance Type: **Free**
3. **Environment Variables** (من Advanced):
   | المتغير | القيمة |
   |---|---|
   | `DATABASE_URL` | Connection string بتاع Neon |
   | `RAFIQ_ACCESS_PASSWORD` | باسورد دخولك للتطبيق (قوي) |
   | `RAFIQ_GUEST_CODE` | كود سرّي لرابط أخوك (مثلاً `rafiq-guest-9x7k2m`) |
   | `RAFIQ_SECRET` | نص عشوائي طويل |
   | `RAFIQ_CRON_TOKEN` | توكن عشوائي للتقرير الدوري |
4. اضغط **Deploy** واستنى لينك `https://raftq-xxxx.onrender.com` (هيتحول لـ `/login` — اكتب باسوردك).
   > Render المجاني بينام بعد 15 دقيقة خمول؛ أول فتح بعد النوم بياخد 30–60 ثانية عادي.

#### 4) نقل بياناتك من اللابتوب لـ Neon (مرة واحدة)
من PowerShell في `C:\Users\Algebaly\rafiq`:
```powershell
pip install "psycopg[binary]"
$env:DATABASE_URL = "postgresql://USER:PASS@ep-xxx.neon.tech/neondb?sslmode=require"
$env:RAFIQ_DB = "C:\Users\Algebaly\rafiq\rafiq.db"
python migrate_to_pg.py
```
السكريبت بينقل كل حاجة: المحادثات والذاكرة والتقييمات والمزاج والعادات واليومية ورسائل الناس + إعدادات Gemini وإعدادات التقرير (والإيميل). **متفقدهوش تاني في نفس اللحظة اللي Render شغال فيها مش مشكلة — الصفوف الجديدة هتبدأ بأرقام بعد أقصى رقم متنقل.**

#### 5) التقرير الدوري على Render (لأن السيرفر بينام)
1. اعمل حساب مجاني على https://cron-job.org (بدون بطاقة) → **Create cronjob**.
2. URL: `https://YOUR-APP.onrender.com/api/cron/report?token=RAFIQ_CRON_TOKEN` (بدّل التوكن باللي حطيته).
3. الجدول: يوميًا الساعة 20:05 (أو الوقت اللي تختاره في إعدادات التقرير).
4. كل يوم الطلب هيصحّي Render ويرسل التقرير لو وقته جه، وبعدها يرجع ينام.

#### 6) الإيميل على Render عبر Resend (SMTP متقفل على المجاني)
1. سجّل على https://resend.com (بدون بطاقة) → **API Keys → Create API Key** وانسخ المفتاح.
2. في التطبيق: **الإعدادات → 📬 تقرير الحالة الدوري → 📨 إيميل Resend**:
   - الصق المفتاح · From: `onboarding@resend.dev` · To: بريدك المسجّل في Resend → علّم على Resend → **حفظ** → **«ابعت التقرير دلوقتي»** للتجربة.
   - (قبل ما تضيف دومين في Resend، الإرسال مسموح للبريد المسجّل في حسابك بس — وده احتياجنا بالظبط.)
3. Telegram / ntfy / Webhook شغالين برضه على Render بدون أي حاجة إضافية.

#### 7) رابط أخوك (الضيوف)
من التطبيق المستضاف: **الإعدادات → 🔐 الوصول والتسجيل → رابط الضيوف** وابعته لأخوك.

---

### الطريقة 0: PythonAnywhere المجاني — من غير بطاقة (بديل)
المميزات: مجاني بدون بطاقة · شغال 24/7 · قرص دائم (SQLite يشتغل زي ما هو) · HTTPS جاهز على `username.pythonanywhere.com` · الـ whitelist بتاعهم بيسمح لـ `googleapis.com` (Gemini) و`api.resend.com` و`api.telegram.org` و`ntfy.sh`.
القيود: SMTP (Gmail) محجوب على الحساب المجاني → استخدم **Resend** (قناة جديدة في إعدادات التقرير) أو Telegram/ntfy · دعم FastAPI لسه beta (ASGI sites) والتفعيل بيكون من الـ Bash console بأداة `pa` — ولو مش متاح فيه fallback بـ WSGI (`wsgi.py` + `a2wsgi`) وScheduled Task لتشغيل `run_report_task.py`.

الخطوات:
1. اعمل حساب مجاني **Beginner** على https://www.pythonanywhere.com/registration/register.html (إيميل + باسورد، من غير بطاقة).
2. من **Files** ارفع ملف `rafiq-host.zip` ثم من **Consoles → Bash**:
   ```
   unzip -o rafiq-host.zip -d rafiq
   mkvirtualenv rafiq --python=python3
   pip install -r rafiq/requirements.txt
   pip install "uvicorn[standard]"
   ```
3. اعمل ملف الإعدادات السرية:
   ```
   cat > ~/rafiq/deploy_env.py <<'EOF'
   import os
   def apply():
       os.environ.setdefault("RAFIQ_ACCESS_PASSWORD", "باسورد-دخولك")
       os.environ.setdefault("RAFIQ_GUEST_CODE", "كود-رابط-الضيوف")
       os.environ.setdefault("RAFIQ_SECRET", "نص-عشوائي-طويل")
   EOF
   ```
4. (للتجربة الأول يمكن) شغّل السيرفر يدويًا: `cd ~/rafiq && python -c "import deploy_env; deploy_env.apply(); import server"` للتأكد إن مفيش أخطاء.
5. انشر الموقع (ASGI beta):
   ```
   pip install --upgrade pythonanywhere
   pa website create --domain USERNAME.pythonanywhere.com --command '/home/USERNAME/.virtualenvs/rafiq/bin/uvicorn --app-dir /home/USERNAME/rafiq --uds ${DOMAIN_SOCKET} server:app'
   ```
   (بدّل `USERNAME` باسم المستخدم بتاعك. لو الأمر رفض على الخطة المجانية: اعمل Web App عادي WSGI بـ `wsgi.py` بعد `pip install a2wsgi`.)
6. للتقارير الدورية: من **Tasks → Scheduled Tasks** اعمل مهمة يومية الساعة 20:05 بالأمر:
   ```
   /home/USERNAME/.virtualenvs/rafiq/bin/python /home/USERNAME/rafiq/run_report_task.py
   ```
7. افتح `https://USERNAME.pythonanywhere.com` → صفحة الدخول → بعدها من الإعدادات (🔐 الوصول والتسجيل) هتلاقي رابط الضيوف، وحمّل/ارفع النسخة الاحتياطية لبياناتك.
8. لإيميل التقرير على PythonAnywhere: اعمل حساب مجاني على https://resend.com (من غير بطاقة) → API Keys → انسخ المفتاح → في إعدادات التقرير علّم على **📨 إيميل Resend** وحط المفتاح والمستلم (وسيبه `onboarding@resend.dev` كمرسل).

### الطريقة 1: Railway (Docker + Volume) — الأسهل (لكن محتاج بطاقة/رصيد)
1. اعمل حساب على https://railway.app (بحساب GitHub).
2. ارفع مجلد `rafiq` على GitHub (مستودع خاص Private) — أو استخدم Railway CLI: `npm i -g @railway/cli` وبعدين `railway init` و `railway up`.
3. في Railway: **New Project → Deploy from GitHub repo** واختار المستودع (هيلاقي `Dockerfile` لوحده).
4. من Service → **Settings → Volumes**: اعمل Volume وحط الـ Mount Path: `/data`.
5. من **Variables** ضيف: `RAFIQ_ACCESS_PASSWORD` و `RAFIQ_GUEST_CODE` و `RAFIQ_SECRET`.
6. من **Settings → Networking → Generate Domain** — هيديك رابط `https://...up.railway.app`.
7. افتح الرابط → هيتحولك لـ `/login` → اكتب باسوردك → التطبيق يفتح.
8. من الإعدادات → 🔐 الوصول والتسجيل: هتلاقي **رابط الضيوف** تبعته لأخوك، وزرار النسخ الاحتياطي.

> ملاحظة: Railway خطة مجانية محدودة/تجريبية وبتطلب أحيانًا بطاقة — راجع صفحة الأسعار وقت النشر.

### الطريقة 2: Oracle Cloud Always Free (سيرفر مجاني دائم 24/7)
مناسبة أكتر لو عايز حاجة **مجانية للأبد وشغالة دايمًا** (والـ Gmail SMTP شغال عليها عادي):
1. اعمل حساب Oracle Cloud (فيه Always Free — محتاج بطاقة للتحقق فقط).
2. اعمل VM صغير (Ubuntu, ARM Ampere أو AMD micro) وافتح بورت 80 في Security List + `ufw allow 80`.
3. ادخل على السيرفر بـ SSH وانقل ملفات التطبيق (المجلد بدون `app/` وبدون `rafiq.db`):
   ```
   sudo apt update && sudo apt install -y docker.io
   cd rafiq
   sudo docker build -t rafiq .
   sudo docker run -d --name rafiq --restart unless-stopped -p 80:8765 \
     -v rafiq_data:/data \
     -e RAFIQ_ACCESS_PASSWORD='باسوردك' \
     -e RAFIQ_GUEST_CODE='كود-الضيوف' \
     -e RAFIQ_SECRET='مفتاح-عشوائي' \
     rafiq
   ```
4. افتح `http://<IP-السيرفر>` — للـ HTTPS الحقيقي ركّب Caddy أو nginx + شهادة (Caddy أبسط: `caddy reverse-proxy --from yourdomain.com --to 127.0.0.1:8765`).
5. السيرفر شغال 24/7 → تقرير الحالة الدوري بيتبعت في معاده بدون ما اللابتوب يكون مفتوح.

### الطريقة 3: Render المجاني — مش منصوح بيها
Render Free بيوقّف الخدمة بعد 15 دقيقة خمول، والقرص المؤقت بيتمسح مع إعادة التشغيل/النشر — يعني الذاكرة والتقارير ممكن تضيع. لو استخدمتها: حط `RAFIQ_ACCESS_PASSWORD` و `RAFIQ_GUEST_CODE`، والـ Start Command: `uvicorn server:app --host 0.0.0.0 --port $PORT`، ومحتاج قاعدة بيانات خارجية للحفاظ على البيانات.

## إزاي بيشتغل الوضع المحمي (لما `RAFIQ_ACCESS_PASSWORD` متظبط)
- **إنت:** أول زيارة بتحوّلك لصفحة `/login` وتكتب باسوردك، وبعدها الكوكيز بتفضل 30 يوم.
- **أخوك/صاحبك:** بياخد **رابط الضيوف** (`/guest?code=...`) — بيقدر بس يكتب اسمه ورسالته (لك أو لرفيق) ومش شايف أي حاجة من بياناتك (المحادثة، الذاكرة، التقييمات).
- **التقارير:** جدولة التقرير شغالة جوه السيرفر — محتاجة الاستضافة شغالة 24/7.
- **الإيميل:** بعض الاستضافات المجانية بتحجب SMTP (بورت 465/587). لو Gmail SMTP اترفض، استخدم **Telegram** أو **ntfy** أو **Webhook** من إعدادات التقرير (كلهم HTTPS وشغالين على أي استضافة)، أو استخدم VPS (الطريقة 2).

## ⚠️ الخصوصية
- بياناتك (المحادثات، الذاكرة، التقييمات) هتكون على السيرفر المستضاف — استخدم باسورد قوي ومتشاركش رابط `/` مع حد.
- النسخة الاحتياطية (`rafiq.db`) فيها مفتاح Gemini وإعدادات الإيميل — خليها في مكان آمن.
- Gemini API معناه إن رسايل المحادثة بتتبعت لجوجل (وده اللي بيخلي الردود سريعة).
