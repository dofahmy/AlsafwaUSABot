"""Telegram long polling bot. No purchases, checkout links, or payment verification via chat."""
import os, re, time, json, logging
from datetime import datetime, timezone
from sqlalchemy import select
from common import trial_until as trial_window_until
from common import (LastSeen, grant_period, Session, CustomerInfo, BLOCK_MARKS, mark_blocked, unmark_blocked, blocked_ids, Customer, Request, Event, Delivery, HistoricalDelivery, PremarketPost, queue_recent_closed,
                    grant, active, utcnow, Credit, credit, eligible, start_trial, add_credits, has_purchased, TRIAL_WINS, PACKAGE_SIZE,
                    TrialPhone, CreditLedger, ExpertRequest, MonthlySub, monthly_until, grant_month, stop_month,
                    TrialHold, TRIAL_MIN_RETURN, release_trial_hold, TRIAL_LEN_DAYS, TrialWindow, set_trial_window, migrate_trial_windows)
from telegram_api import call,send,send_photo,send_document,send_markup
from i18n_signals import localize
import i18n_ui
import telegram_api
LOG=logging.getLogger('rajih.bot')
logging.basicConfig(level=logging.INFO)
ADMINS={int(s) for s in os.getenv('ADMIN_TELEGRAM_IDS','').replace(' ','').split(',') if s.isdigit()}
UI_LANG_AUTO=os.environ.get('UI_LANG_AUTO','1')!='0'      # واجهة البوت بلغة تطبيق العميل
LOC=i18n_ui.Localizer(ADMINS,Session,CustomerInfo)
if UI_LANG_AUTO:telegram_api.set_localizer(LOC)
TRIAL_DAYS=int(os.getenv('TRIAL_DAYS','3'))
TRIAL_SESSIONS=int(os.getenv('TRIAL_SESSIONS','2'))     # التجربة المجانية = عدد جلسات تداول
from datetime import timedelta
from zoneinfo import ZoneInfo
NY=ZoneInfo('America/New_York')
# أجازات البورصة الأمريكية (السوق مقفول طول اليوم)
US_HOLIDAYS={'2026-11-26','2026-12-25','2027-01-01','2027-01-18','2027-02-15','2027-03-26','2027-05-31',
             '2027-06-18','2027-07-05','2027-09-06','2027-11-25','2027-12-24'}


def _is_session(d):
    return d.weekday()<5 and d.strftime('%Y-%m-%d') not in US_HOLIDAYS


def trial_until(now_utc=None,sessions=None):
    """نهاية التجربة: آخر الجلسة رقم N (الساعة ٨ بالليل نيويورك، بعد التداول بعد الإغلاق).
    لو التفعيل قبل افتتاح السوق (٩:٣٠ نيويورك) في يوم تداول، اليوم ده بيتحسب أول جلسة."""
    sessions=sessions or TRIAL_SESSIONS
    now=(now_utc or utcnow()).astimezone(NY)
    d=now.date()
    if not (_is_session(d) and (now.hour,now.minute)<(9,30)):
        d+=timedelta(days=1)
    n=0
    while True:
        if _is_session(d):
            n+=1
            if n==sessions:break
        d+=timedelta(days=1)
    return datetime(d.year,d.month,d.day,20,0,tzinfo=NY).astimezone(timezone.utc)

PERIOD_DAYS=int(os.getenv('MANUAL_SUBSCRIPTION_DAYS','30'))
WHOP_CHECKOUT_URL=(os.getenv('WHOP_CHECKOUT_URL') or 'https://whop.com/checkout/plan_iD20tgprZcehh').strip()   # باقة ١٠ توصيات
WHOP_PLAN_ID=os.getenv('WHOP_PLAN_ID') or WHOP_CHECKOUT_URL.rstrip('/').split('/')[-1]
WHOP_API_KEY=os.getenv('WHOP_API_KEY','').strip()
# مع مفتاح Whop: الزرار بيعمل لكل عميل صفحة دفع خاصة فيها الـ ID بتاعه، علشان الرصيد يتضاف لوحده بعد الدفع
SUBSCRIBE_BTN=({'text':'💳 اشترك الآن','callback_data':'buy'} if WHOP_API_KEY else
               {'text':'💳 اشترك الآن','url':WHOP_CHECKOUT_URL} if WHOP_CHECKOUT_URL else
               {'text':'💳 اشترك الآن','callback_data':'request:subscription'})


# الاشتراك الشهري: خطة Whop منفصلة (شهرية). لو مش متحددة ← زرار الشهري بيبعت طلب للإدارة تفعّله يدويًا
WHOP_MONTHLY_CHECKOUT_URL=(os.getenv('WHOP_MONTHLY_CHECKOUT_URL') or '').strip()
WHOP_MONTHLY_PLAN_ID=(os.getenv('WHOP_MONTHLY_PLAN_ID') or ((re.search(r'plan_[A-Za-z0-9]+',WHOP_MONTHLY_CHECKOUT_URL) or re.search(r'[^/?#]+$',WHOP_MONTHLY_CHECKOUT_URL.split('?')[0].rstrip('/'))).group(0) if WHOP_MONTHLY_CHECKOUT_URL else '')).strip()
WHOP_WEEK_CHECKOUT_URL=(os.getenv('WHOP_WEEK_CHECKOUT_URL') or '').strip()
WHOP_WEEK_PLAN_ID=(os.getenv('WHOP_WEEK_PLAN_ID') or ((re.search(r'plan_[A-Za-z0-9]+',WHOP_WEEK_CHECKOUT_URL) or re.search(r'[^/?#]+$',WHOP_WEEK_CHECKOUT_URL.split('?')[0].rstrip('/'))).group(0) if WHOP_WEEK_CHECKOUT_URL else '')).strip()
WEEK_PRICE=(os.getenv('WEEK_PRICE') or '9').strip()
AUTO_WEEK_OFFER=os.getenv('AUTO_WEEK_OFFER','0')=='1'   # 1 = عرض الأسبوع بالفلوس يتبعت تلقائي مع نهاية التجربة (الافتراضي: يدوي بـ /weekoffer بس)
MONTHLY_PRICE=os.getenv('MONTHLY_PRICE','').strip()


def _fmt_date(d):
    d=d.astimezone(NY)
    return f'{d.day} {AR_MONTHS[d.month-1]} {d.year}'


def whop_link(tid,plan=None,fallback=None):
    """صفحة دفع Whop خاصة بالعميل (الـ ID بتاعه في metadata). لو فشلت ← الرابط العام."""
    import requests as rq
    plan=plan or WHOP_PLAN_ID
    fallback=fallback or WHOP_CHECKOUT_URL
    if not WHOP_API_KEY:return fallback
    head={'Authorization':f'Bearer {WHOP_API_KEY}','Content-Type':'application/json'}
    meta={'telegram_id':str(tid)}
    for body in ({'variant_id':plan,'metadata':meta},{'plan_id':plan,'metadata':meta}):
        try:
            r=rq.post('https://api.whop.com/api/v1/checkout_configurations',json=body,headers=head,timeout=20)
            if r.ok and r.json().get('purchase_url'):return r.json()['purchase_url']
            LOG.warning('whop checkout %s: %s',r.status_code,r.text[:300])
        except Exception as exc:LOG.warning('whop checkout failed: %s',exc)
    return fallback


SHOW_PACKAGE=os.getenv('SHOW_PACKAGE','0')=='1'          # باقة الـ١٠ توصيات مخفية لحد ما تتغير لـ1
PROMO_CODE=(os.getenv('PROMO_CODE') or '').strip()   # من متغيرات ريلواي؛ مش موجود أو فاضي = من غير سطر البرومو كود
PROMO_DISCOUNT=(os.getenv('PROMO_DISCOUNT') or '').strip()
PROMO_PRICE=(os.getenv('PROMO_PRICE') or '').strip()
TRIAL_END_MSG=os.getenv('TRIAL_END_MSG','1')!='0'      # لما التجربة تخلص: رسالة + عرض الاشتراك بلينك الدفع
TRIAL_END_HEAD='🎉 انتهت تجربتك المجانية في بوت الصفوة.'
TRIAL_END_TAIL='شكرًا لتجربتك معنا! للاستمرار في استلام التوصيات فور صدورها، اشترك الآن:\n\n'
TRIAL_END_TEXT=TRIAL_END_HEAD+'\n'+TRIAL_END_TAIL
TRIAL_EXTEND_CONTACT=(os.getenv('TRIAL_EXTEND_CONTACT') or 'Noctis_xX').strip().lstrip('@')   # فاضي/0 = من غير زرار التمديد
if TRIAL_EXTEND_CONTACT=='0':TRIAL_EXTEND_CONTACT=''
TRIAL_EXTEND_TEXT='🎁 هل تريد تمديد تجربتك المجانية؟ اضغط على الزر أدناه للتواصل معنا مباشرة.'
TRIAL_EXTEND_BTN='💬 طلب تمديد التجربة'
TRIAL_REOPEN_TEXT=('🎁 هدية من بوت الصفوة: لاحظنا أن نتائج التوصيات خلال تجربتك المجانية لم تكن بالمستوى الذي نطمح إليه، '
                   'لذلك أعدنا فتح تجربتك المجانية.\n'
                   'ستصلك التوصيات الجديدة هنا فور صدورها حتى يصل إجمالي عائد توصياتك إلى {n}%.')
TRIAL_REOPEN_DAYS=float(os.getenv('TRIAL_REOPEN_DAYS',str(TRIAL_LEN_DAYS or 7)))
TRIAL_REOPEN_TEXT_DAYS=('🎁 هدية من بوت الصفوة: لاحظنا أن نتائج التوصيات خلال تجربتك المجانية لم تكن بالمستوى الذي نطمح إليه، '
                        'لذلك أعدنا فتح تجربتك المجانية حتى {d}.\n'
                        'ستصلك التوصيات الجديدة هنا فور صدورها.')   # السعر بعد الخصم زي ما هو على Whop؛ لو موجود السعر القديم بيتشطب   # قيمة الخصم زي ما هي على Whop (مثلاً 83%)؛ اختياري

def send_buy(uid,intro=''):
    url=whop_link(uid)
    price=os.getenv('PACKAGE_PRICE','50')
    ents=[]
    if MONTHLY_PRICE and PROMO_PRICE:
        old=f'{MONTHLY_PRICE} دولار'
        head='📅 الاشتراك الشهري — '
        u16=lambda t:len(t.encode('utf-16-le'))//2
        ents=[{'type':'strikethrough','offset':u16(head),'length':u16(old)},
              {'type':'bold','offset':u16(head+old+' '),'length':u16(f'{PROMO_PRICE} دولار')}]
        mprice=f' — {old} {PROMO_PRICE} دولار'
    else:
        mprice=f' — {MONTHLY_PRICE} دولار' if MONTHLY_PRICE else ''
    text='📅 الاشتراك الشهري'+mprice+'\nجميع التوصيات لمدة شهر كامل من لحظة التفعيل.\n\n'
    if PROMO_CODE:
        text+=(f'🎁 استخدم البرومو كود {PROMO_CODE} لخصم {PROMO_DISCOUNT} على الاشتراك الشهري.\n\n' if PROMO_DISCOUNT else
               f'🎁 استخدم البرومو كود {PROMO_CODE} للحصول على خصم على الاشتراك الشهري.\n\n')
    if SHOW_PACKAGE:
        text=('اختر طريقة الاشتراك:\n\n'+text+
              f'💳 باقة {PACKAGE_SIZE} توصيات — {price} دولار\nيمكنك شراء أكثر من باقة، ويُضاف رصيدها تلقائيًا بعد الدفع.\n\n')
    text+='الدفع آمن عبر Whop.'
    if WHOP_MONTHLY_PLAN_ID:
        mbtn={'text':'📅 الاشتراك الشهري','url':whop_link(uid,WHOP_MONTHLY_PLAN_ID,WHOP_MONTHLY_CHECKOUT_URL or None)}
    else:
        mbtn={'text':'📅 الاشتراك الشهري','callback_data':'request:monthly'}
    kb=[[mbtn]]
    if SHOW_PACKAGE: kb.append([{'text':f'💳 باقة {PACKAGE_SIZE} توصيات','url':url}])
    if intro:                                   # رسالة قبل العرض (زي انتهاء التجربة) في نفس الرسالة
        sh=len(intro.encode('utf-16-le'))//2
        ents=[dict(e,offset=e['offset']+sh) for e in ents]
        text=intro+text
    send(uid,text,kb,entities=ents or None)
EXPERT_BTN={'text':'🧑‍💼 استشر خبيرًا — 1$','callback_data':'expert'}
EXPERT_URL=os.getenv('EXPERT_URL','https://whop.com/t-fb19/only-1-per-consultation/')
MAIN_MENU=[[{'text':'☀️ نظرة قبل الافتتاح','callback_data':'pre'}],
           [{'text':'📈 توصياتي اليوم','callback_data':'today'}, {'text':'📊 نتائج توصياتي','callback_data':'mine'}],
           [SUBSCRIBE_BTN],
           [{'text':'👤 حسابي','callback_data':'account'}],
           [EXPERT_BTN],
           [{'text':'🎧 خدمة العملاء','callback_data':'contact'}]]

# قائمة الأوامر (زرار Menu جنب خانة الكتابة) — بتتسجل في تيليجرام أول ما البوت يشتغل
BOT_COMMANDS=[
    {'command':'start','description':'بدء الاستخدام'},
    {'command':'premarket','description':'نظرة قبل الافتتاح'},
    {'command':'today','description':'توصياتي اليوم'},
    {'command':'mine','description':'نتائج توصياتي هذا الشهر'},
    {'command':'subscribe','description':'الاشتراك الآن'},
    {'command':'account','description':'بيانات اشتراكي'},
    {'command':'expert','description':'استشر خبيرًا مقابل 1$'},
    {'command':'contact','description':'خدمة العملاء'},
]
SUPPORT_USERNAME=os.getenv('SUPPORT_USERNAME','').lstrip('@')

# الكلام اللي بيظهر لأي حد يفتح البوت قبل ما يدوس «ابدأ» (تحت صورة المدخل)
_TLD=f'{TRIAL_LEN_DAYS:g}'
TRIAL_LEN_TXT=('أسبوع' if TRIAL_LEN_DAYS==7 else f'{_TLD} أيام')
BOT_DESCRIPTION="""👑 الصفوة | توصيات لحظية على الأسهم الأمريكية

🎯 توصيات بسعر شراء وأهداف واضحة ووقف خسارة
⚡ تنبيهات فورية عند التفعيل وتحقق الأهداف أو الوقف
☀️ نظرة يومية قبل افتتاح السوق الأمريكي
🛡️ مستوى التذبذب مع كل توصية وإدارة واضحة للمراكز

🎁 تجربة مجانية حتى تحقيق 5 توصيات ناجحة
اضغط «ابدأ» وتبدأ تجربتك المجانية فورًا"""
if TRIAL_LEN_DAYS>0:BOT_DESCRIPTION=BOT_DESCRIPTION.replace('🎁 تجربة مجانية حتى تحقيق 5 توصيات ناجحة',f'🎁 تجربة مجانية لمدة {TRIAL_LEN_TXT}')
# السطر اللي بيظهر في صفحة البوت (About) ولما حد يشارك البوت
BOT_SHORT_DESCRIPTION="توصيات لحظية على الأسهم الأمريكية بأهداف ووقف خسارة واضح — جرّبها مجانًا حتى 5 توصيات ناجحة"
if TRIAL_LEN_DAYS>0:BOT_SHORT_DESCRIPTION=BOT_SHORT_DESCRIPTION.replace("حتى 5 توصيات ناجحة",f"لمدة {TRIAL_LEN_TXT}")   # يوزر حساب خدمة العملاء (اختياري)

LANG_AR={'ar':'عربي','en':'إنجليزي','fr':'فرنساوي','de':'ألماني','es':'إسباني','tr':'تركي','fa':'فارسي',
         'ru':'روسي','ur':'أردو','id':'إندونيسي','ms':'ملايو','it':'إيطالي','pt':'برتغالي','hi':'هندي',
         'ars':'عربي (سعودي)','arz':'عربي (مصري)','acm':'عربي (عراقي)','afb':'عربي (خليجي)','apc':'عربي (شامي)',
         'ajp':'عربي (شامي جنوبي)','acw':'عربي (حجازي)','acq':'عربي (يمني تعزي-عدني)','ayl':'عربي (ليبي)',
         'aeb':'عربي (تونسي)','ary':'عربي (مغربي)','arq':'عربي (جزائري)','ayn':'عربي (يمني صنعاني)'}
_PROFILE_SEEN={}


def save_profile(frm):
    """بنحفظ الاسم واللغة والبريميوم من بيانات تيليجرام اللي بتيجي مع كل رسالة (لو اتغيرت بس)."""
    if not frm or not frm.get('id') or frm.get('is_bot'):return
    tid=frm['id']
    key=(frm.get('first_name'),frm.get('last_name'),frm.get('language_code'),frm.get('is_premium'))
    if _PROFILE_SEEN.get(tid)==key:return
    try:
        with Session.begin() as db:
            ci=db.get(CustomerInfo,tid)
            if not ci:ci=CustomerInfo(telegram_id=tid);db.add(ci)
            ci.first_name=(frm.get('first_name') or '')[:128] or None
            ci.last_name=(frm.get('last_name') or '')[:128] or None
            if frm.get('language_code'):ci.lang=frm['language_code'][:16];LOC.remember(tid,ci.lang)
            ci.premium=bool(frm.get('is_premium'))
            ci.updated_at=utcnow()
        _PROFILE_SEEN[tid]=key
    except Exception:LOG.exception('save_profile %s',tid)


def _fill_from_getchat(tid):
    """للعملاء القدام: نجيب الاسم والـ Bio مرة واحدة من getChat."""
    try:ch=call('getChat',{'chat_id':tid})
    except Exception:return None
    try:
        with Session.begin() as db:
            ci=db.get(CustomerInfo,tid)
            if not ci:ci=CustomerInfo(telegram_id=tid);db.add(ci)
            ci.first_name=(ch.get('first_name') or '')[:128] or None
            ci.last_name=(ch.get('last_name') or '')[:128] or None
            ci.bio=(ch.get('bio') or '')[:256] or None
            ci.updated_at=utcnow()
            if ch.get('username'):
                c=db.get(Customer,tid)
                if c and c.username!=ch['username']:c.username=ch['username']
    except Exception:LOG.exception('getChat save %s',tid)
    return ch


def info(tid):
    with Session() as db:
        ci=db.get(CustomerInfo,tid)
        c=db.get(Customer,tid)
        d={'name':' '.join(x for x in ((ci.first_name if ci else None),(ci.last_name if ci else None)) if x),
           'lang':ci.lang if ci else None,'premium':ci.premium if ci else None,'phone':ci.phone if ci else None,
           'bio':ci.bio if ci else None,'username':(c.username if c else '') or ''}
        d['whatsapp']=db.scalar(select(ExpertRequest.whatsapp).where(ExpertRequest.telegram_id==tid,
                                ExpertRequest.whatsapp.is_not(None)).order_by(ExpertRequest.id.desc()).limit(1))
    return d


def ensure_user(tid,username=''):
    unmark_blocked(tid)                 # كلّم البوت تاني ← يرجع يستلم
    with Session.begin() as db:
        c=db.get(Customer,tid)
        if not c: db.add(Customer(telegram_id=tid,username=username))
        elif username and c.username!=username:c.username=username

def account(tid):
    with Session() as db:
        cr=db.get(Credit,tid)
        mu=monthly_until(db,tid)
        if not eligible(db,tid):
            return 'حالة الاشتراك: غير نشط. يمكنك الاشتراك من «💳 اشترك الآن».'
        lines=['👤 بيانات اشتراكك']
        if mu:
            left=max(0,(mu-utcnow()).days)
            dleft=('أقل من يوم' if not left else 'يوم واحد' if left==1 else 'يومان' if left==2 else
                   f'{left} أيام' if left<=10 else f'{left} يومًا')
            lines.append(f'📅 الاشتراك الشهري ساري حتى {_fmt_date(mu)} (متبقٍ {dleft})')
        if cr and cr.balance>0:lines.append(f'💳 رصيدك: {_count(cr.balance,"توصية","توصيات")}')
        tu=trial_window_until(db,tid) if TRIAL_LEN_DAYS>0 else None
        if cr and cr.mode=='trial' and not mu and TRIAL_LEN_DAYS>0:
            if tu and tu>utcnow():
                hl=(tu-utcnow()).total_seconds()/3600
                nd=int((hl+12)//24)
                dleft=('أقل من يوم' if hl<24 else 'يوم واحد' if nd<=1 else 'يومان' if nd==2 else f'{nd} أيام')
                lines.append(f'🎁 التجربة المجانية سارية حتى {_fmt_date(tu)} (متبقٍ {dleft})')
        elif cr and cr.mode=='trial' and cr.trial_wins<TRIAL_WINS and not mu:
            lines.append(f'🎁 التجربة المجانية: {cr.trial_wins} من {TRIAL_WINS} توصيات ناجحة')
        elif cr and cr.mode=='trial' and not mu and eligible(db,tid):
            h=db.get(TrialHold,tid)
            lines.append(f'🎁 التجربة المجانية مستمرة حتى يصل إجمالي العائد إلى {TRIAL_MIN_RETURN:g}%'
                         +(f' (الآن {h.trial_ret:+.1f}%)' if h and h.trial_ret is not None else ''))
        if not mu or (cr and cr.balance>0):
            lines.append('\nℹ️ التوصية التي تضرب وقف الخسارة نعوّضك عنها بتوصية، والتوصية التي لا تُفعَّل لا تُحتسب.')
        return '\n'.join(lines)

KIND_AR={
    'open':'🟢 مفتوحة — لم تصل إلى هدف أو وقف بعد',
    'target1':'🎯 حققت الهدف الأول',
    'target2':'🎯🎯 حققت الهدف الثاني',
    'target3':'🎯🎯🎯 حققت الهدف الثالث',
    'target4':'🏆 حققت الهدف الرابع',
    'breakeven':'🔒 حققت الهدف الأول ثم أُغلق الباقي على سعر الشراء',
    'stop':'⛔ ضربت وقف الخسارة',
    'eod':'🔔 تم إغلاقها نهاية اليوم دون هدف أو وقف',
    'activated':'🟢 تم تفعيلها — لم تصل إلى هدف أو وقف بعد',
    'cancelled':'🚫 ملغية لعدم تفعيل سعر الشراء',
    'halted':'⏸️ تداول السهم متوقف — الصفقة لا تزال مفتوحة',
    'rest_closed':'🎯 حققت الهدف الأول ثم أُغلقت الكمية المتبقية',
    'exit_entry':'↩️ أُغلقت على سعر الشراء بعد تعديل التوصية',
}


def _entry_price(text):
    import re
    m=re.search(r'سعر (?:الدخول|الشراء):\s*([0-9.]+)',text or '')
    return m.group(1) if m else ''


def _pct(text):
    """النسبة اللي في رسالة الحدث، زي (+11.93%) أو (-12.00%)."""
    import re
    m=re.findall(r'\(([+\-−]?[0-9]+(?:\.[0-9]+)?)%\)',text or '')
    if not m:return None
    try:return float(m[-1].replace('−','-'))
    except ValueError:return None


def _num(pattern,text):
    import re
    m=re.search(pattern,text or '')
    try:return float(m.group(1)) if m else None
    except ValueError:return None


def _pct_from_levels(open_text,ev):
    """لو رسالة الحدث مافيهاش نسبة (من نسخة قديمة للماسح): نحسبها من أسعار رسالة التوصية."""
    entry=_num(r'سعر (?:الدخول|الشراء):\s*([0-9.]+)',open_text)
    if not entry:return None
    if ev.kind=='target1':p=_num(r'الهدف الأول:\s*([0-9.]+)',open_text)
    elif ev.kind=='target2':p=_num(r'الهدف الثاني:\s*([0-9.]+)',open_text)
    elif ev.kind=='target3':p=_num(r'الهدف الثالث:\s*([0-9.]+)',open_text)
    elif ev.kind=='target4':p=_num(r'الهدف الرابع:\s*([0-9.]+)',open_text)
    elif ev.kind=='stop':p=_num(r'وقف الخسارة:\s*([0-9.]+)',open_text)
    elif ev.kind=='breakeven':p=_num(r'الهدف الأول:\s*([0-9.]+)',open_text)   # بيتحسب على الهدف الأول
    else:p=_num(r'آخر سعر\s*([0-9.]+)',ev.payload)
    return round((p/entry-1)*100,2) if p else None


def _count(n,one,many):
    if n==1:return f'{one} واحدة'
    if n==2:return {'توصية':'توصيتان','جلسة':'جلستين','يوم':'يومان','شهر':'شهران'}.get(one,f'2 {one}')
    return f'{n} {many if 3<=n<=10 else one}'


def _fmt_day(d):
    return d.strftime('%d/%m')


EXPIRED_COMMANDS=[{'command':'subscribe','description':'اشترك الآن'},{'command':'expert','description':'استشر خبيرًا مقابل 1$'},
                  {'command':'contact','description':'خدمة العملاء'}]


def subscribe_kb():
    return [[SUBSCRIBE_BTN]]


def expired_kb():
    """العميل اللي تجربته أو رصيده خلص: زرار الاشتراك وزرار خدمة العملاء بس."""
    return [[SUBSCRIBE_BTN],[EXPERT_BTN]]          # اللي اشتراكه خلص ما بقاش مشترك مدفوع، فمافيش زرار خدمة العملاء


SUPPORT_PAID_ONLY=os.getenv('SUPPORT_PAID_ONLY','1')!='0'
SUPPORT_ONLY_PAID_TEXT=('🎧 خدمة العملاء متاحة للمشتركين فقط.\n'
                        'اشترك من «💳 اشترك الآن» لتتمكن من التواصل مع فريق الصفوة، '
                        'أو اضغط «🧑\u200d💼 استشر خبيرًا — 1$» لسؤال خبير.')
_SUPPORT_NOTICE={}


def can_contact(uid):
    """خدمة العملاء للمشتركين المدفوعين اللي اشتراكهم شغال بس (مش التجربة المجانية ولا اللي اشتراكه خلص)."""
    if not SUPPORT_PAID_ONLY or uid in ADMINS:return True
    try:
        with Session() as db:
            return has_purchased(db,uid) and active(db.get(Customer,uid))
    except Exception:
        LOG.exception('can_contact %s',uid);return False


def support_only_paid(uid,quiet=False):
    """رد على غير المشترك؛ مع quiet بيترد مرة واحدة كل نص ساعة بس علشان الرسايل الكتير ما يترد عليها كلها."""
    if quiet and time.time()-_SUPPORT_NOTICE.get(uid,0)<1800:return
    _SUPPORT_NOTICE[uid]=time.time()
    send(uid,SUPPORT_ONLY_PAID_TEXT,[[SUBSCRIBE_BTN],[EXPERT_BTN]])


def support_kb():
    """زرار خدمة العملاء: بيفتح محادثة حساب الدعم لو SUPPORT_USERNAME متحدد."""
    if SUPPORT_USERNAME:
        return [[{'text':'💬 خدمة العملاء','url':f'https://t.me/{SUPPORT_USERNAME}'}]]
    return [[{'text':'💬 خدمة العملاء','callback_data':'contact'}]]


def _paid_before(db,tid):
    return has_purchased(db,tid)


def expired_state(uid):
    """None لو العميل جديد أو اشتراكه شغال؛ 'trial' لو تجربته خلصت؛ 'sub' لو اشتراكه المدفوع خلص."""
    if uid in ADMINS:return None
    with Session() as db:
        c=db.get(Customer,uid)
        if not c or eligible(db,uid):return None
        cr=db.get(Credit,uid)
        if not cr or cr.mode=='none':return None              # عميل جديد ما بدأش لسه
        return 'sub' if _paid_before(db,uid) else 'trial'


def ended_short(state):
    return 'انتهت فترة التجربة المجانية' if state=='trial' else 'انتهى اشتراكك'


def set_expired_commands(uid,expired):
    """العميل اللي اشتراكه خلص: قايمة الأوامر بتاعته بتبقى «بدء الاستخدام» و«خدمة العملاء» بس."""
    try:
        lang=LOC.lang(uid) if UI_LANG_AUTO else None
        cmds=i18n_ui.commands(EXPIRED_COMMANDS,lang) if lang else EXPIRED_COMMANDS
        if expired:call('setMyCommands',{'commands':cmds,'scope':{'type':'chat','chat_id':uid}})
        else:call('deleteMyCommands',{'scope':{'type':'chat','chat_id':uid}})
    except Exception:LOG.warning('chat commands for %s failed',uid)


MONTHLY_REMIND_DAYS=int(os.getenv('MONTHLY_REMIND_DAYS','2'))


def _monthly_ended(db,tid):
    """الاشتراك الشهري هو اللي خلص (مش الرصيد)؟"""
    m=db.get(MonthlySub,tid)
    return bool(m and m.until is not None)


def trial_result_message(tid):
    """رسالة نهاية التجربة: نتيجة توصيات العميل + زرار «طلب تمديد التجربة». (النص، الأزرار)"""
    sm=''
    try:sm=trial_summary(tid)
    except Exception:LOG.exception('trial summary %s',tid)
    if TRIAL_EXTEND_CONTACT:
        return (TRIAL_END_HEAD+'\n\n'+(sm or '')+TRIAL_EXTEND_TEXT,
                [[{'text':TRIAL_EXTEND_BTN,'url':trial_extend_url(tid,sm)}]]),sm
    return None,sm


def send_trial_offer(tid):
    """رسالة نهاية التجربة — مرة واحدة بس لكل عميل (علامة في سجل الرصيد)."""
    from common import _ledger
    with Session.begin() as db:
        again=db.scalar(select(CreditLedger.id).where(CreditLedger.telegram_id==tid,CreditLedger.kind=='trial_reopen'))
        gift=db.scalar(select(CreditLedger.id).where(CreditLedger.telegram_id==tid,CreditLedger.kind=='gift',CreditLedger.ref==GIFT_REF))
        ref=f'trial_offer:{GIFT_REF}' if gift else 'trial_offer:2' if again else 'trial_offer'   # بعد التجربة الإضافية أو الهدية: الرسالة بتتبعت تاني مرة واحدة
        if not _ledger(db,tid,ref,'trial_offer',0):return False
    try:
        msg,sm=trial_result_message(tid)
        if msg:
            send(tid,*msg)
            with Session.begin() as db:_ledger(db,tid,'trial_results','trial_results',0)   # علشان /trialresults ما يبعتهاش تاني
        else:
            send_buy(tid,TRIAL_END_HEAD+'\n\n'+sm+TRIAL_END_TAIL if sm else TRIAL_END_TEXT)
        return True
    except Exception:
        LOG.warning('trial end offer to %s failed',tid);return False


_TRRES_RUNNING=[False]


def trial_results_targets(days=None):
    """العملاء اللي تجربتهم خلصت (وما اشتروش) وما وصلتهمش رسالة النتيجة قبل كده. days = اللي خلصت في آخر كام يوم بس."""
    with Session() as db:
        ended=_trial_ended_map(db)
        done=set(db.scalars(select(CreditLedger.telegram_id).where(CreditLedger.kind=='trial_results')).all())
        blocked=blocked_ids(db)
    lim=utcnow()-timedelta(days=days) if days else None
    return sorted(t for t,d in ended.items() if t not in done and t not in blocked and t not in ADMINS and (lim is None or d>=lim))


def trial_results_send_all(admin,days=None):
    """بيبعت رسالة النتيجة لكل العملاء المختارين في الخلفية (بنفس حد سرعة الإرسال)، وبعدها تقرير للإدارة."""
    from common import _ledger
    if _TRRES_RUNNING[0]:send(admin,'⏳ الإرسال شغال بالفعل، استني لما يخلص.');return
    ids=trial_results_targets(days)
    def run():
        _TRRES_RUNNING[0]=True;sent=fail=empty=blocked=0
        try:
            for tid in ids:
                try:
                    msg,_=trial_result_message(tid)
                    if not msg or 'نتيجتها:' not in msg[0]:
                        empty+=1                    # مالوش توصيات ← ما يتبعتلوش، وما يتعدّش تاني
                        with Session.begin() as db:_ledger(db,tid,'trial_results','trial_results',0)
                        continue
                    _RATE.wait()
                    send(tid,*msg)
                    with Session.begin() as db:_ledger(db,tid,'trial_results','trial_results',0)
                    sent+=1
                except Exception as e:
                    if any(m in str(e) for m in BLOCK_MARKS):
                        blocked+=1
                        try:mark_blocked(tid)
                        except Exception:pass
                    else:
                        fail+=1;LOG.warning('trial results to %s failed: %s',tid,str(e)[:120])
        finally:
            _TRRES_RUNNING[0]=False
        send(admin,f'✅ خلص إرسال رسالة نتيجة التجربة\n📨 اتبعتت: {sent}\n🚫 حاظرين البوت: {blocked}\n⚠️ فشل: {fail}\n➖ مالهمش توصيات: {empty}')
    import threading
    threading.Thread(target=run,daemon=True,name='trial-results').start()
    send(admin,f'⏳ بدأ الإرسال لـ {len(ids)} عميل. هيوصلك تقرير لما يخلص.')


def trial_extend_url(tid,summary=''):
    """لينك محادثة الإدارة ومعاه رسالة جاهزة في خانة الكتابة (t.me/<user>?text=): طلب التمديد + الـ ID + نتيجة التجربة."""
    from urllib.parse import quote
    with Session() as db:
        c=db.get(Customer,tid)
    who=f'@{c.username}' if c and c.username else ''
    draft=f'مرحبًا، أرغب في تمديد تجربتي المجانية في بوت الصفوة.\nID: {tid}'+(f' ({who})' if who else '')
    if summary:draft+='\n\n'+summary.strip().replace('التي وصلتك','التي وصلتني')
    return f'https://t.me/{TRIAL_EXTEND_CONTACT}?text='+quote(draft[:900])


def week_offer_status(tid):
    """عرض تمديد الأسبوع اتبعت للعميل إمتى (بتوقيت مصر) — فاضي لو ما اتبعتش."""
    with Session() as db:
        t=db.scalar(select(CreditLedger.created_at).where(CreditLedger.telegram_id==tid,CreditLedger.kind=='week_offer'))
    if not t:return ''
    if t.tzinfo is None:t=t.replace(tzinfo=timezone.utc)
    return 'اتبعت '+t.astimezone(ZoneInfo('Africa/Cairo')).strftime('%Y-%m-%d %H:%M')+' مصر'


def send_week_offer(tid):
    """عرض تمديد التجربة أسبوع — مرة واحدة بس لكل عميل."""
    from common import _ledger
    with Session.begin() as db:
        if not _ledger(db,tid,'week_offer','week_offer',0):return False
    text=(f'🎁 عرض خاص لك: مدّد تجربتك في بوت الصفوة أسبوعًا كاملًا بـ {WEEK_PRICE} دولار فقط.\n'
          'ستصلك جميع التوصيات الجديدة لمدة 7 أيام من لحظة التفعيل.\n\n'
          'الدفع آمن عبر Whop.')
    kb=[[{'text':f'🎁 تمديد أسبوع — {WEEK_PRICE}$','url':whop_link(tid,WHOP_WEEK_PLAN_ID,WHOP_WEEK_CHECKOUT_URL or None)}]]
    try:
        send(tid,text,kb);return True
    except Exception:
        LOG.warning('week offer to %s failed',tid)
        try:                              # الإرسال فشل ← نشيل العلامة علشان يتبعت تاني بعدين
            with Session.begin() as db:
                db.execute(CreditLedger.__table__.delete().where(CreditLedger.telegram_id==tid,
                           CreditLedger.ref=='week_offer',CreditLedger.kind=='week_offer'))
        except Exception:LOG.exception('week offer unmark %s',tid)
        return False


# ===== تقارير التوصيات لكل عميل =====
RES_AR={'target4':'الهدف الرابع','target3':'الهدف الثالث','target2':'الهدف الثاني','target1':'الهدف الأول',
        'breakeven':'الهدف الأول','rest_closed':'الهدف الأول','stop':'وقف خسارة','eod':'أُغلقت نهاية اليوم',
        'exit_entry':'أُغلقت على سعر الشراء','cancelled':'ملغية لعدم التفعيل','halted':'السهم متوقف',
        'open':'مفتوحة','activated':'مفتوحة'}
WIN_KINDS=('target4','target3','target2','target1','breakeven','rest_closed')


def customer_signals(db,tid,cache=None):
    """كل التوصيات اللي وصلت للعميل: [(sid, اليوم, السهم, الوقت, سعر الشراء, kind, pct)] مرتبة بالتاريخ.
    cache: dict مشترك بين العملا (نفس التوصية بتتحسب مرة واحدة)."""
    from common import is_replay
    ids=set(db.scalars(select(Event.signal_id).join(Delivery,Delivery.event_id==Event.id)
                   .where(Delivery.telegram_id==tid,Event.kind=='open',Delivery.status=='sent')).all())
    out=[]
    for sid in sorted(ids,key=lambda x:(x.split(':')[0],x.split(':')[2:4])):
        if cache is not None and sid in cache:
            row=cache[sid]
            if row:out.append(row)
            continue
        opened,last,pct=_status(db,sid)
        if not opened or is_replay(opened.payload):
            if cache is not None:cache[sid]=None
            continue
        parts=sid.split(':')
        m=re.search(r'سعر الشراء[^\d\n]{0,12}([\d]+(?:\.[\d]+)?)',opened.payload or '')
        row=(sid,parts[0],parts[1],':'.join(parts[2:4]),float(m.group(1)) if m else None,last.kind,pct)
        if cache is not None:cache[sid]=row
        out.append(row)
    return out


# كود الدولة في أول رقم الموبايل ← الدولة (الأطول الأول)
PHONE_CC={'966':'السعودية','20':'مصر','971':'الإمارات','965':'الكويت','974':'قطر','973':'البحرين','968':'عُمان',
          '962':'الأردن','964':'العراق','963':'سوريا','961':'لبنان','970':'فلسطين','972':'فلسطين/إسرائيل','967':'اليمن',
          '212':'المغرب','213':'الجزائر','216':'تونس','218':'ليبيا','249':'السودان','222':'موريتانيا','252':'الصومال','253':'جيبوتي',
          '90':'تركيا','98':'إيران','92':'باكستان','91':'الهند','93':'أفغانستان','880':'بنغلاديش','62':'إندونيسيا','60':'ماليزيا',
          '1':'أمريكا/كندا','44':'بريطانيا','49':'ألمانيا','33':'فرنسا','34':'إسبانيا','39':'إيطاليا','31':'هولندا','32':'بلجيكا',
          '46':'السويد','47':'النرويج','45':'الدنمارك','41':'سويسرا','43':'النمسا','7':'روسيا/كازاخستان','380':'أوكرانيا',
          '86':'الصين','81':'اليابان','82':'كوريا','234':'نيجيريا','254':'كينيا','27':'جنوب أفريقيا','55':'البرازيل','52':'المكسيك',
          '61':'أستراليا','994':'أذربيجان','998':'أوزبكستان','992':'طاجيكستان','996':'قيرغيزستان','993':'تركمانستان'}


def phone_country(phone):
    d=''.join(ch for ch in str(phone or '') if ch.isdigit()).lstrip('0')
    if not d:return None
    for n in (3,2,1):
        if d[:n] in PHONE_CC:return PHONE_CC[d[:n]]
    return 'أخرى'


def countries_report(admin):
    """عدد العملاء من كل دولة (من رقم الموبايل اللي اتسجل)، مقسّمين حسب الحالة، ونسبة اللي اشتروا."""
    with Session() as db:
        grp=_all_groups(db)
        ph={}
        for t,p_ in db.execute(select(TrialPhone.telegram_id,TrialPhone.phone)).all():ph.setdefault(t,p_)
        for i in db.scalars(select(CustomerInfo).where(CustomerInfo.phone.isnot(None))).all():
            if i.phone:ph.setdefault(i.telegram_id,i.phone)
        bought=set(db.scalars(select(CreditLedger.telegram_id).where(CreditLedger.kind.in_(('purchase','admin','month','month_admin')))).all())
    st={}
    for tid,g in grp.items():
        if tid in ADMINS:continue
        c=phone_country(ph.get(tid)) or 'مش معروف (مفيش رقم)'
        r=st.setdefault(c,{'all':0,'paid':0,'trial':0,'expired':0,'new':0,'bought':0})
        r['all']+=1;r[g]=r.get(g,0)+1
        if tid in bought:r['bought']+=1
    rows=sorted(st.items(),key=lambda kv:(kv[0].startswith('مش معروف'),-kv[1]['all']))
    known=sum(v['all'] for k,v in st.items() if not k.startswith('مش معروف'))
    lines=[f'🌍 العملاء حسب الدولة (من رقم الموبايل) — معروف {known} من {sum(v["all"] for v in st.values())}','']
    for k,v in rows[:25]:
        pr=f' | اشتروا {v["bought"]} ({v["bought"]/v["all"]:.0%})' if v['bought'] else ''
        lines.append(f'{k}: {v["all"]} — 💳 {v["paid"]} | 🎁 {v["trial"]} | ⛔ {v["expired"]}'+(f' | 🆕 {v["new"]}' if v['new'] else '')+pr)
    lines.append('\n💳 مشتركين حاليين | 🎁 في التجربة | ⛔ تجربتهم/اشتراكهم خلص | 🆕 لسه ما بدأوش')
    data=_xlsx([('الدول',[['الدولة','الكل','مشتركين حاليين','في التجربة','خلصت','لسه ما بدأوش','اشتروا قبل كده','نسبة الشراء %']]+
                [[k,v['all'],v['paid'],v['trial'],v['expired'],v['new'],v['bought'],round(v['bought']/v['all']*100,1)] for k,v in rows])])
    txt='\n'.join(lines)
    try:send_document(admin,data,'safwa_countries.xlsx',txt if len(txt)<=1000 else lines[0])
    except Exception:LOG.exception('countries xlsx failed')
    if len(txt)>1000:send(admin,txt[:4000])


VOL_LEVELS=('منخفض','متوسط','مرتفع')


def volatility_report(admin,level=None,since=None):
    """كل التوصيات حسب «مستوى التذبذب» (أو «مستوى المخاطرة» في التوصيات القديمة) اللي اتكتب فيها، ونتيجة كل واحدة."""
    from common import is_replay
    rows=[];by={k:[] for k in VOL_LEVELS+('مش مكتوب',)}
    with Session() as db:
        for e in db.scalars(select(Event).where(Event.kind=='open').order_by(Event.id)).all():
            sid=e.signal_id or ''
            if not sid or is_replay(e.payload):continue
            parts=sid.split(':')
            if len(parts)<4 or (since and parts[0]<since):continue
            m=re.search(r'مستوى (?:التذبذب|المخاطرة): (منخفض|متوسط|مرتفع)',e.payload or '')
            lv=m.group(1) if m else 'مش مكتوب'
            _,last,pct=_status(db,sid)
            k=last.kind if last else 'open'
            me=re.search(r'سعر الشراء[^\d\n]{0,12}([\d]+(?:\.[\d]+)?)',e.payload or '')
            r=(sid,parts[0],parts[1],':'.join(parts[2:4]),float(me.group(1)) if me else None,k,pct)
            by[lv].append(r)
            rows.append([parts[0],parts[1],':'.join(parts[2:4]),r[4] or '',lv,RES_AR.get(k,k),round(pct,2) if pct is not None else ''])
    def line(name,rs):
        w,l,rets=_sig_totals(rs)
        op=sum(1 for r in rs if r[5] in ('open','activated'))
        days=len({r[1] for r in rs})
        return (f'{name}: {len(rs)} توصية في {days} يوم | ✅ {w} ❌ {l}'+(f' | مفتوحة {op}' if op else '')
                +(f' | نجاح {round(w/(w+l)*100)}%' if w+l else '')+(f' | متوسط {sum(rets)/len(rets):+.2f}% | إجمالي {sum(rets):+.1f}%' if rets else ''))
    show=[level] if level else [k for k in by if by[k]]
    head=['📊 التوصيات حسب مستوى التذبذب'+(f' (من {since})' if since else '')]
    head+=[line(k,by[k]) for k in show if by.get(k)]
    if level and not by.get(level):head.append(f'مفيش توصيات مستوى التذبذب فيها «{level}».')
    sel=[r for r in rows if not level or r[4]==level]
    if not sel:send(admin,'\n'.join(head));return
    data=_xlsx([('التوصيات',[['اليوم','السهم','الوقت (نيويورك)','سعر الشراء','مستوى التذبذب','النتيجة','العائد %']]+sel)])
    cap='\n'.join(head)
    try:send_document(admin,data,f'safwa_volatility_{level or "all"}.xlsx',cap if len(cap)<=1000 else head[0])
    except Exception:LOG.exception('volatility report failed');send(admin,cap)


DAY_ICON={'target4':'🏆','target3':'🎯🎯🎯','target2':'🎯🎯','target1':'🎯','breakeven':'🔒','rest_closed':'🎯','stop':'⛔',
          'eod':'🔔','exit_entry':'↩️','cancelled':'🚫','halted':'⏸️','open':'⏳','activated':'🟢'}


def _last_signal_day(db,before=None):
    """آخر يوم فيه توصيات من الماسح الحي (قبل يوم معيّن لو اتحدد)."""
    for e in db.scalars(select(Event).where(Event.kind=='open').order_by(Event.id.desc()).limit(400)).all():
        sid=e.signal_id or ''
        if not sid or ':' not in sid:continue
        from common import is_replay
        if is_replay(e.payload):continue
        d=sid.split(':')[0]
        if not before or d<before:return d
    return None


def day_summary(day=None):
    """ملخص توصيات يوم (افتراضي النهارده بتوقيت نيويورك): كل توصية وحالتها دلوقتي + الأداء لحد دلوقتي."""
    from common import is_replay
    today=datetime.now(NY).strftime('%Y-%m-%d')
    with Session() as db:
        if not day:day=today
        evs=[e for e in db.scalars(select(Event).where(Event.kind=='open',Event.signal_id.like(f'{day}:%')).order_by(Event.id)).all()
             if not is_replay(e.payload)]
        note=''
        if not evs and day==today:
            last=_last_signal_day(db)
            if last:
                note=f'مفيش توصيات النهارده ({today}) لحد دلوقتي — ده ملخص آخر يوم:\n';day=last
                evs=[e for e in db.scalars(select(Event).where(Event.kind=='open',Event.signal_id.like(f'{day}:%')).order_by(Event.id)).all()
                     if not is_replay(e.payload)]
        rows=[];lv=None
        for e in evs:
            sid=e.signal_id;parts=sid.split(':')
            if len(parts)<4:continue
            m=re.search(r'مستوى (?:التذبذب|المخاطرة): (منخفض|متوسط|مرتفع)',e.payload or '')
            if m:lv=m.group(1)                       # مستوى التذبذب بيتحدث خلال اليوم ← آخر توصية
            me=re.search(r'سعر الشراء[^\d\n]{0,12}([\d]+(?:\.[\d]+)?)',e.payload or '')
            _,last,pct=_status(db,sid)
            k=last.kind if last else 'open'
            if k=='open' and '⏳' not in (e.payload or ''):k='activated'   # اتبعتت والسعر عند سعر الشراء ← مفعّلة من الأول
            rows.append((sid,day,parts[1],':'.join(parts[2:4]),me.group(1) if me else '',k,pct))
    kb=[[{'text':'🔄 تحديث','callback_data':f'adm:today:{day}' if day!=today else 'adm:today'},
         {'text':'📅 اليوم اللي قبله','callback_data':f'adm:today:prev:{day}'}],
        [{'text':'🏠 القائمة','callback_data':'adm:menu'}]]
    head=f'📈 ملخص توصيات {day}'+(' (النهارده)' if day==today else '')+(f' — التذبذب دلوقتي {lv}' if lv and day==today else f' — التذبذب {lv}' if lv else '')
    if not rows:return note+head+'\n\nمفيش توصيات في اليوم ده.',kb
    lines=[]
    for sid,_,sym,tm,entry,k,pct in sorted(rows,key=lambda r:r[3]):
        st='مستنية التفعيل' if k=='open' else 'مفتوحة' if k=='activated' else RES_AR.get(k,k)
        if k=='target1':st+=' — والباقي لسه مفتوح'
        lines.append(f"{DAY_ICON.get(k,'•')} {tm} {sym} ({entry}) — {st}"+(f' {pct:+.1f}%' if pct is not None else ''))
    w,l,rets=_sig_totals(rows)
    eod=sum(1 for r in rows if r[5] in ('eod','exit_entry'));canc=sum(1 for r in rows if r[5]=='cancelled')
    op=sum(1 for r in rows if r[5] in ('open','activated','halted'))
    tot=[f'التوصيات: {len(rows)}',f'✅ أهداف {w}',f'❌ وقف {l}']
    if eod:tot.append(f'🔔 آخر اليوم {eod}')
    if op:tot.append(f'⏳ مفتوحة {op}')
    if canc:tot.append(f'🚫 ملغية {canc}')
    perf=[]
    if w+l:perf.append(f'نسبة النجاح {round(w/(w+l)*100)}%')
    if rets:perf.append(f'إجمالي العائد {sum(rets):+.1f}%');perf.append(f'متوسط التوصية {sum(rets)/len(rets):+.2f}%')
    txt=note+head+'\n\n'+'\n'.join(lines)+'\n\n'+' | '.join(tot)+('\n'+' | '.join(perf) if perf else '')
    if op:txt+='\n(العائد محسوب على اللي خلصت بس — المفتوحة لسه ما اتحسبتش)'
    return txt[:4000],kb


_HOLD_CHECK=[0.0]


def release_trial_holds(force=False):
    """كل ٥ دقايق: اللي في «التجربة الممتدة» (عدّوا الـ٥ نجاحات) ← لو إجمالي العائد وصل TRIAL_MIN_RETURN٪ التجربة تخلص."""
    if TRIAL_LEN_DAYS>0:return
    if not force and time.time()-_HOLD_CHECK[0]<300:return
    _HOLD_CHECK[0]=time.time()
    with Session.begin() as db:
        cache={}
        for h in db.scalars(select(TrialHold).where(TrialHold.hold==True)).all():
            rows=customer_signals(db,h.telegram_id,cache)
            _,_,rets=_sig_totals(rows)
            h.trial_ret=round(sum(rets),2);h.updated_at=utcnow()
            if h.trial_ret>=TRIAL_MIN_RETURN:h.hold=False


def _sig_totals(rows):
    w=sum(1 for r in rows if r[5] in WIN_KINDS);l=sum(1 for r in rows if r[5]=='stop')
    rets=[r[6] for r in rows if r[6] is not None and r[5] not in ('cancelled','halted','open','activated')]
    rets+=[0.0 for r in rows if r[5]=='exit_entry' and r[6] is None]
    return w,l,rets


def _xlsx(sheets):
    """ملف إكسيل بسيط من غير مكتبات: sheets=[(الاسم,[صفوف])] — الصف الأول عناوين، والشيت من اليمين للشمال."""
    import io,zipfile
    from xml.sax.saxutils import escape
    def col(i):
        s_=''
        while True:
            i,r=divmod(i,26);s_=chr(65+r)+s_
            if i==0:return s_
            i-=1
    def cell(ref,v,head):
        st=' s="1"' if head else ''
        if isinstance(v,bool):v='نعم' if v else ''
        if isinstance(v,(int,float)) and v==v:return f'<c r="{ref}"{st}><v>{v}</v></c>'
        if v is None or v=='':return ''
        return f'<c r="{ref}" t="inlineStr"{st}><is><t xml:space="preserve">{escape(str(v))}</t></is></c>'
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml','<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   +''.join(f'<Override PartName="/xl/worksheets/sheet{i+1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(len(sheets)))+'</Types>')
        z.writestr('_rels/.rels','<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr('xl/workbook.xml','<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   +''.join(f'<sheet name="{escape(n[:31])}" sheetId="{i+1}" r:id="rId{i+1}"/>' for i,(n,_) in enumerate(sheets))+'</sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels','<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   +''.join(f'<Relationship Id="rId{i+1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i+1}.xml"/>' for i in range(len(sheets)))
                   +f'<Relationship Id="rId{len(sheets)+1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
        z.writestr('xl/styles.xml','<?xml version="1.0" encoding="UTF-8"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
                   '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FFDDEBF7"/></patternFill></fill></fills>'
                   '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
                   '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
                   '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
                   '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/></cellXfs>'
                   '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
        for i,(_,rows) in enumerate(sheets):
            ncol=max((len(r) for r in rows),default=1)
            widths=''.join(f'<col min="{j+1}" max="{j+1}" width="{min(40,max(10,max((len(str(r[j])) for r in rows if j<len(r)),default=8)+2))}" customWidth="1"/>' for j in range(ncol))
            body=''.join(f'<row r="{ri+1}">'+''.join(cell(f'{col(ci)}{ri+1}',v,ri==0) for ci,v in enumerate(r))+'</row>' for ri,r in enumerate(rows))
            z.writestr(f'xl/worksheets/sheet{i+1}.xml','<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                       '<sheetViews><sheetView rightToLeft="1" workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
                       f'<cols>{widths}</cols><sheetData>{body}</sheetData></worksheet>')
    return buf.getvalue()


def send_signals_report(admin,only=None):
    """تقرير إكسيل: ملخص لكل عميل + كل توصية وصلته ونتيجتها. only=ID لعميل واحد."""
    summary=[['ID','اليوزر','الاسم','لغة التطبيق','الحالة','تاريخ الدخول','عدد التوصيات','ناجحة','وقف','نهاية اليوم/سعر الشراء','مفتوحة/ملغية',
              'نسبة النجاح %','إجمالي العائد %','متوسط العائد %','أول توصية','آخر توصية','دفع قبل كده','بداية الاشتراك الحالي','الاشتراك حتى']]
    detail=[['ID','اليوزر','اليوم','السهم','الوقت (نيويورك)','سعر الشراء','النتيجة','العائد %']]
    with Session() as db:
        q=select(Customer).order_by(Customer.created_at)
        if only:q=q.where(Customer.telegram_id==only)
        old=set() if only else _old_trials(db)          # تجربتهم خلصت من أكتر من HIDE_OLD_TRIAL_DAYS يوم ← مش في التقرير
        for c in db.scalars(q).all():
            tid=c.telegram_id
            if tid in old:continue
            rows=customer_signals(db,tid)
            cr=db.get(Credit,tid);mode=cr.mode if cr else 'none';ok=eligible(db,tid)
            state=('مشترك' if mode=='paid' and ok else 'في التجربة' if mode=='trial' and ok else
                   'اشتراكه خلص' if mode=='paid' else 'تجربته خلصت' if mode=='trial' else 'جديد')
            if not rows and not only:continue
            info=db.get(CustomerInfo,tid)
            name=' '.join(x for x in ((info.first_name if info else ''),(info.last_name if info else '')) if x)
            user=('@'+c.username) if c.username else ''
            w,l,rets=_sig_totals(rows)
            other=sum(1 for r in rows if r[5] in ('eod','exit_entry'))
            openc=sum(1 for r in rows if r[5] in ('open','activated','cancelled','halted'))
            lg=(info.lang or '') if info else ''
            ms=db.get(MonthlySub,tid)
            summary.append([tid,user,name,LANG_AR.get(lg.split('-')[0],lg) if lg else '',state,c.created_at.astimezone(NY).strftime('%Y-%m-%d') if c.created_at else '',
                            len(rows),w,l,other,openc,round(w/(w+l)*100) if w+l else '',round(sum(rets),2) if rets else '',
                            round(sum(rets)/len(rets),2) if rets else '',rows[0][1] if rows else '',rows[-1][1] if rows else '',
                            bool(_paid_before(db,tid)),
                            (ms.started_at.astimezone(NY).strftime('%Y-%m-%d') if ms and ms.started_at else ''),
                            (ms.until.astimezone(NY).strftime('%Y-%m-%d') if ms and ms.until else '')])
            for sid,day,sym,tm,entry,k,pct in rows:
                detail.append([tid,user,day,sym,tm,entry,RES_AR.get(k,k),round(pct,2) if pct is not None else ''])
    if len(summary)==1:
        send(admin,'لا توجد توصيات وصلت لأي عميل بعد.' if not only else 'العميل ده ما وصلتلوش توصيات لسه.');return
    data=_xlsx([('ملخص العملاء',summary),('التوصيات',detail)])
    fn=f'safwa_signals_{only}.xlsx' if only else f'safwa_signals_{datetime.now(NY):%Y-%m-%d}.xlsx'
    try:send_document(admin,data,fn,f'📊 تقرير التوصيات — {len(summary)-1} عميل، {len(detail)-1} توصية')
    except Exception:LOG.exception('signals report failed');send(admin,'التقرير ما اتبعتش، جرّبي تاني.')


AR_MONTHS=('يناير','فبراير','مارس','أبريل','مايو','يونيو','يوليو','أغسطس','سبتمبر','أكتوبر','نوفمبر','ديسمبر')


def trial_summary(tid):
    """حصاد التجربة المجانية للعميل: عدد التوصيات ونتايجها، إجمالي العائد ومتوسطه، ونتيجة كل يوم."""
    with Session() as db:
        rows=[r for r in customer_signals(db,tid) if r[5] not in ('cancelled',)]
    if not rows:return ''
    w,l,rets=_sig_totals(rows)
    eod=sum(1 for r in rows if r[5] in ('eod','exit_entry','halted'))
    op=sum(1 for r in rows if r[5] in ('open','activated'))
    n=len(rows)
    out='📊 التوصيات التي وصلتك خلال التجربة، وهذه نتيجتها:\n'
    out+=f'• {n} توصية: {w} حققت أهدافها، و{l} ضربت وقف الخسارة، و{eod} أُغلقت نهاية اليوم'+(f'، و{op} ما زالت مفتوحة' if op else '')+'.\n'
    if rets:
        out+=f'• إجمالي العائد {sum(rets):+.1f}%، أي بمتوسط {sum(rets)/len(rets):+.1f}% للتوصية.\n'
    days={}
    for r in rows:
        if r[6] is not None and r[5] not in ('open','activated','halted'):days[r[1]]=days.get(r[1],0.0)+r[6]
    if days:
        ds=sorted(days)[-10:]
        out+=('• كل الأيام كانت رابحة:\n' if all(days[d]>0 for d in days) else '• نتيجة كل يوم:\n')
        for d in ds:
            y,m,dd=d.split('-')
            out+=f'   - {int(dd)} {AR_MONTHS[int(m)-1]}: {days[d]:+.1f}%\n'
    return out+'\n'


# ===== التقرير اليومي لعملاء التجربة =====
TRIAL_DAY_REPORT=os.getenv('TRIAL_DAY_REPORT','1')!='0'       # بيتبعت للإدارة لوحده الساعة 4:20 بعد قفلة السوق


def _avg(x):
    x=list(x);return sum(x)/len(x) if x else 0.0


CAIRO=ZoneInfo('Africa/Cairo')
from sqlalchemy import func
def new_trials_text(day=None):
    """عدد التجارب الجديدة اللي اتفعّلت في يوم (بتوقيت القاهرة)، مع مقارنة بامبارح وتوزيع بالساعة."""
    from datetime import date as _date
    d=_date.fromisoformat(day) if day else datetime.now(CAIRO).date()
    def rng(x):
        a=datetime(x.year,x.month,x.day,tzinfo=CAIRO);return a,a+timedelta(days=1)
    with Session() as db:
        def ids(x):
            a,b=rng(x)
            return sorted({r.telegram_id for r in db.scalars(select(Request).where(Request.kind=='trial',Request.status=='approved',
                           Request.decided_at>=a,Request.decided_at<b)).all()})
        today=ids(d); yest=ids(d-timedelta(days=1))
        a,b=rng(d)
        times=[r.decided_at for r in db.scalars(select(Request).where(Request.kind=='trial',Request.status=='approved',
               Request.decided_at>=a,Request.decided_at<b)).all()]
        new_users=db.scalar(select(func.count(Customer.telegram_id)).where(Customer.created_at>=a,Customer.created_at<b)) or 0
        paid=sum(1 for t in today if _paid_before(db,t))
    hours={}
    for t in times:
        if t.tzinfo is None:t=t.replace(tzinfo=timezone.utc)
        h=t.astimezone(CAIRO).hour;hours[h]=hours.get(h,0)+1
    now=datetime.now(CAIRO)
    lines=[f'🎁 التجارب الجديدة — {d.isoformat()} (بتوقيت القاهرة)'+(f' لحد الساعة {now:%H:%M}' if d==now.date() else ''),
           f'اتفعّلت: {len(today)} تجربة',
           f'دخلوا البوت لأول مرة: {new_users} عميل',
           f'امبارح كله: {len(yest)} تجربة']
    if paid:lines.append(f'منهم اشتركوا بالفعل: {paid}')
    if hours:
        lines+=['','بالساعة:']+[f'  {h:02d}:00 — {n}' for h,n in sorted(hours.items())]
    return '\n'.join(lines)

def _aw(d):
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _dist_txt(rows):
    """كام عميل خد كام توصية — أرقام صحيحة: «5 توصيات: 120 عميل • 4 توصيات: 60 عميل»."""
    from collections import Counter
    c=Counter(r['n'] for r in rows)
    return ' • '.join(f'{_count(k,"توصية","توصيات")}: {v} عميل' for k,v in sorted(c.items(),reverse=True))


def trial_day_report(admin,day=None,auto=False):
    """كل عميل في التجربة: أخد كام توصية النهارده ونتيجة يومه — رسالة ملخص + ملف إكسيل."""
    from common import trial_group, _ledger
    day=day or datetime.now(NY).strftime('%Y-%m-%d')
    with Session() as db:
        sids=set(db.scalars(select(Event.signal_id).where(Event.kind=='open',Event.signal_id.like(f'{day}:%'))).all())
        if not sids:
            if not auto:send(admin,f'مفيش توصيات يوم {day}.')
            return
        tids=set(db.scalars(select(Delivery.telegram_id).join(Event,Event.id==Delivery.event_id)
                            .where(Event.kind=='open',Event.signal_id.in_(sids),Delivery.status=='sent')).all())
        cache={};rows=[];detail=[]
        old=_old_trials(db)
        for tid in sorted(tids):
            cr=db.get(Credit,tid)
            if tid in old or not cr or cr.mode!='trial' or _paid_before(db,tid):continue
            allrows=customer_signals(db,tid,cache)
            today=[r for r in allrows if r[1]==day]
            if not today:continue
            w,l,rets=_sig_totals(today)
            _,_,all_rets=_sig_totals(allrows)
            c=db.get(Customer,tid);info=db.get(CustomerInfo,tid)
            name=' '.join(x for x in ((info.first_name if info else ''),(info.last_name if info else '')) if x)
            other=sum(1 for r in today if r[5] in ('eod','exit_entry'))
            openc=sum(1 for r in today if r[5] in ('open','activated','halted'))
            canc=sum(1 for r in today if r[5]=='cancelled')
            net=round(sum(rets),2)
            rows.append({'tid':tid,'user':('@'+c.username) if c and c.username else '','name':name,'grp':trial_group(tid)+1,
                         'n':len(today)-canc,'w':w,'l':l,'o':other,'op':openc,'net':net,
                         'wins':cr.trial_wins,'tot':round(sum(all_rets),2) if all_rets else 0.0,
                         'state':'في التجربة' if eligible(db,tid) else 'تجربته خلصت'})
            for sid,d,sym,tm,entry,k,pct in today:
                detail.append([tid,rows[-1]['user'],trial_group(tid)+1,sym,tm,entry,RES_AR.get(k,k),round(pct,2) if pct is not None else ''])
        # كل توصية: وصلت لأنهي مجموعات وكام عميل تجربة
        from common import is_trial_only
        per_sig=[]
        for sid in sorted(sids,key=lambda x:':'.join(x.split(':')[2:4])):
            got=set(db.scalars(select(Delivery.telegram_id).join(Event,Event.id==Delivery.event_id)
                               .where(Event.kind=='open',Event.signal_id==sid)).all())
            tr=[t for t in got if is_trial_only(db,t)]
            per_sig.append((sid.split(':')[1],':'.join(sid.split(':')[2:4]),sorted({trial_group(t)+1 for t in tr}),len(tr)))
        last_sig=max(tm for _,tm,_,_ in per_sig) if per_sig else None
        # عملاء التجربة الشغالين اللي ما وصلهمش ولا توصية النهارده
        _cr,_mon,_hold=_bulk_state(db)
        active_trial=[t for t in db.scalars(select(Customer.telegram_id)).all()
                      if (c_:=_cr.get(t)) and c_.mode=='trial' and c_.balance<=0 and t not in _mon and _ok_bulk(t,c_,_mon,_hold)]
        got_today=set(db.scalars(select(Delivery.telegram_id).join(Event,Event.id==Delivery.event_id)
                                 .where(Event.kind=='open',Event.signal_id.in_(sids))).all())
        none_today=[t for t in active_trial if t not in got_today]
        none_rows=[]
        # بدأ التجربة إمتى: آخر موافقة على طلب تجربة، أو آخر «تجربة إضافية» لو أحدث
        starts={}
        if none_today:
            for t_,d_ in db.execute(select(Request.telegram_id,Request.decided_at).where(Request.telegram_id.in_(none_today),
                                    Request.kind=='trial',Request.status=='approved')).all():
                if d_ and (t_ not in starts or _aw(d_)>starts[t_]):starts[t_]=_aw(d_)
            for t_,d_ in db.execute(select(CreditLedger.telegram_id,CreditLedger.created_at).where(CreditLedger.telegram_id.in_(none_today),
                                    CreditLedger.kind=='trial_reopen')).all():
                if d_ and (t_ not in starts or _aw(d_)>starts[t_]):starts[t_]=_aw(d_)
        for t in none_today:
            c=db.get(Customer,t);info=db.get(CustomerInfo,t);g=trial_group(t)+1
            st=starts.get(t);stn=st.astimezone(NY) if st else None
            if stn is None:why='مش معروف بدأ إمتى'
            elif stn.strftime('%Y-%m-%d')>day:why='بدأ بعد اليوم ده'
            else:
                stm=stn.strftime('%H:%M') if stn.strftime('%Y-%m-%d')==day else '00:00'
                mine=[tm for _,tm,gs,_ in per_sig if tm>=stm and g in gs]
                why=('بدأ بعد الافتتاح — أول توصية ليه مع توصيات قبل الافتتاح' if FIRST_PREOPEN and stm>='09:30' else
                     'بدأ بعد آخر توصية' if last_sig and stm>last_sig else
                     'ما طلعتش توصية لمجموعته بعد ما بدأ' if not mine else
                     f'⚠️ كان في التجربة وما وصلهوش {len(mine)} توصية')
            none_rows.append([t,('@'+c.username) if c and c.username else '',
                              ' '.join(x for x in ((info.first_name if info else ''),(info.last_name if info else '')) if x),
                              g,stn.strftime('%Y-%m-%d %H:%M') if stn else '',
                              c.created_at.astimezone(NY).strftime('%Y-%m-%d %H:%M') if c and c.created_at else '',why])
        if auto:
            with Session.begin() as db2:
                if not _ledger(db2,0,f'trialday:{day}','report',0):return       # اتبعت قبل كده
    if not rows:
        if not auto:send(admin,f'مفيش عملاء في التجربة أخدوا توصيات يوم {day}.\n👥 عملاء تجربة شغالين: {len(active_trial)}')
        return
    nets=[r['net'] for r in rows]
    win=sum(1 for x in nets if x>0);lose=sum(1 for x in nets if x<0);flat=len(nets)-win-lose
    lines=[f'📋 تقرير عملاء التجربة — {day}',
           f'العملاء اللي أخدوا توصيات: {len(rows)} | التوصيات اللي طلعت: {len(sids)}',
           f'✅ كسبانين: {win} ({win/len(rows):.0%}) | ❌ خسرانين: {lose} ({lose/len(rows):.0%}) | ➖ متعادلين: {flat}',
           f'متوسط نتيجة اليوم: {_avg(nets):+.1f}% | أحسن عميل {max(nets):+.1f}% | أوحش عميل {min(nets):+.1f}%',
           'عدد التوصيات اللي وصلت لكل عميل: '+_dist_txt(rows),'',
           'حسب المجموعة:']
    for g in sorted({r['grp'] for r in rows}):
        rg=[r for r in rows if r['grp']==g];ng=[r['net'] for r in rg]
        lines.append(f'  المجموعة {g}: {len(rg)} عميل | '
                     f'متوسط اليوم {_avg(ng):+.1f}% | كسبانين {sum(1 for x in ng if x>0)} خسرانين {sum(1 for x in ng if x<0)}\n'
                     f'     التوصيات: {_dist_txt(rg)}')
    ended=sum(1 for r in rows if r['state']!='في التجربة')
    if ended:lines.append(f'\n🏁 تجربتهم خلصت: {ended} عميل')
    lines+=['','التوصيات ووصلت لمين من عملاء التجربة:']
    for sym,tm,gs,n in per_sig:
        lines.append(f'  {tm} {sym} — المجموعات {"، ".join(map(str,gs)) or "—"} | {n} عميل')
    lines.append(f'\n👥 عملاء تجربة شغالين ما وصلهمش ولا توصية النهارده: {len(none_rows)}'
                 +(' ('+'، '.join(f'مجموعة {g}: {sum(1 for r in none_rows if r[3]==g)}' for g in sorted({r[3] for r in none_rows}))+')' if none_rows else ''))
    if none_rows:
        from collections import Counter
        wc=Counter('⚠️' if r[6].startswith('⚠️') else r[6] for r in none_rows)
        order=['بدأ بعد آخر توصية','بدأ بعد اليوم ده','ما طلعتش توصية لمجموعته بعد ما بدأ','مش معروف بدأ إمتى']
        for k in order:
            if wc.get(k):lines.append(f'  • {k}: {wc[k]}')
        bad=[r for r in none_rows if r[6].startswith('⚠️')]
        lines.append(f'  • ⚠️ كانوا في التجربة وقت توصية لمجموعتهم وما وصلتهمش: {len(bad)}'
                     +(' — '+'، '.join(str(r[0]) for r in bad[:10])+(' …' if len(bad)>10 else '') if bad else ''))
    if day==datetime.now(NY).strftime('%Y-%m-%d') and datetime.now(NY).hour<16:
        lines.append('⏳ اليوم لسه ما خلصش: التوصيات المفتوحة نتيجتها مش محسوبة لسه')
    head=[['ID','اليوزر','الاسم','المجموعة','توصيات النهارده','ناجحة','وقف','نهاية اليوم/سعر الشراء','مفتوحة/متوقفة',
           'نتيجة اليوم %','نجاحات التجربة','إجمالي عائد التجربة %','الحالة']]
    body=[[r['tid'],r['user'],r['name'],r['grp'],r['n'],r['w'],r['l'],r['o'],r['op'],r['net'],r['wins'],r['tot'],r['state']]
          for r in sorted(rows,key=lambda x:x['net'])]
    data=_xlsx([('ملخص اليوم',head+body),('التوصيات',[['ID','اليوزر','المجموعة','السهم','الوقت (نيويورك)','سعر الشراء','النتيجة','العائد %']]+detail),
                ('ما وصلهمش توصيات',[['ID','اليوزر','الاسم','المجموعة','بدأ التجربة (نيويورك)','دخل البوت (نيويورك)','السبب']]
                                     +sorted(none_rows,key=lambda r:(not r[6].startswith('⚠️'),r[4])))])
    text='\n'.join(lines)
    try:
        send_document(admin,data,f'safwa_trial_day_{day}.xlsx',text if len(text)<=1000 else f'📋 تقرير عملاء التجربة — {day}')
        if len(text)>1000:send(admin,text[:4000])
    except Exception:
        LOG.exception('trial day report');send(admin,text[:4000])


def auto_trial_day_report():
    if not TRIAL_DAY_REPORT:return
    now=datetime.now(NY)
    if now.weekday()>=5 or not (now.hour==16 and now.minute>=20 or now.hour>=17):return
    day=now.strftime('%Y-%m-%d')
    with Session() as db:                # اتبعت النهارده؟ ← ما نحسبش التقرير كل دقيقة (كان بيعطّل البوت طول الليل)
        if db.scalar(select(CreditLedger.id).where(CreditLedger.telegram_id==0,CreditLedger.ref==f'trialday:{day}',
                                                    CreditLedger.kind=='report')):return
    for a in ADMINS:
        try:trial_day_report(a,day,auto=True)
        except Exception:LOG.exception('auto trial day report')
        break           # العلامة بتتحط مرة واحدة؛ الإدارة التانية بتاخد التقرير من الأمر


def check_expiries():
    """كل دقيقة: أي تجربة أو اشتراك خلص ← رسالة للعميل، والقوايم تختفي ويفضل زرار خدمة العملاء بس."""
    from common import _ledger
    remind=[]
    with Session.begin() as db:
        for m in db.scalars(select(MonthlySub)).all():
            u=m.until if m.until.tzinfo else m.until.replace(tzinfo=timezone.utc)
            left=u-utcnow()
            if timedelta(0)<left<=timedelta(days=MONTHLY_REMIND_DAYS):
                cr=db.get(Credit,m.telegram_id)
                if cr and cr.balance>0:continue           # عنده رصيد باقات هيكمل بيه
                if _ledger(db,m.telegram_id,f'remind:{u.isoformat()}','month_remind',0):remind.append((m.telegram_id,u))
    for tid,u in remind:
        try:send(tid,f'⏰ اشتراكك الشهري في الصفوة ينتهي في {_fmt_date(u)}.\nللاستمرار دون انقطاع اضغط «اشترك الآن» وجدّد اشتراكك.',subscribe_kb())
        except Exception:LOG.warning('monthly reminder to %s failed',tid)
    try:release_trial_holds()
    except Exception:LOG.exception('trial holds')
    try:auto_trial_day_report()
    except Exception:LOG.exception('trial day report')
    with Session.begin() as db:
        ended,back=[],[]
        crs,mon,hold=_bulk_state(db)
        for c in db.scalars(select(Customer).where(Customer.status.in_(('active','expired')))).all():
            cr=crs.get(c.telegram_id)
            ok=_ok_bulk(c.telegram_id,cr,mon,hold)
            if c.status=='active' and not ok and cr and cr.mode!='none':
                c.status='expired';ended.append((c.telegram_id,_paid_before(db,c.telegram_id),_monthly_ended(db,c.telegram_id)))
            elif c.status=='expired' and ok:                  # رجعله رصيد (تعويض أو شراء)
                c.status='active';back.append(c.telegram_id)
    for tid in back:
        set_expired_commands(tid,False)
        try:send(tid,'✅ تم تفعيل اشتراكك، وستصلك التوصيات الجديدة فور صدورها.',MAIN_MENU)
        except Exception:pass
    for tid,paid,monthly in ended:
        sent_note=''
        if not paid:
            so=send_trial_offer(tid) if TRIAL_END_MSG else None   # التجربة خلصت: رسالة + عرض الاشتراك بلينك الدفع الخاص بالعميل
            wo=None
            if AUTO_WEEK_OFFER and WHOP_WEEK_PLAN_ID:
                time.sleep(1)
                wo=send_week_offer(tid)
            st=week_offer_status(tid)
            if st:wtxt='✅ '+st
            elif not AUTO_WEEK_OFFER:wtxt='❌ ما اتبعتش (الإرسال التلقائي مقفول)'
            elif not WHOP_WEEK_PLAN_ID:wtxt='❌ ما اتبعتش (لينك خطة الأسبوع مش متحط)'
            else:wtxt='❌ الإرسال فشل (غالبًا العميل حاظر البوت)'
            sent_note=('\n📨 رسالة نهاية التجربة: '+('—' if so is None else '✅' if so else '❌')+'\n📨 عرض التمديد: '+wtxt)
        if paid:
            msg=('انتهى اشتراكك الشهري. يسعدنا استمرارك معنا؛ اضغط «اشترك الآن» لتجديد الاشتراك.' if monthly else
                 ('انتهى رصيدك من التوصيات. يسعدنا استمرارك معنا؛ اضغط «اشترك الآن» لإضافة باقة جديدة.' if SHOW_PACKAGE else
                 'انتهى رصيدك من التوصيات. يسعدنا استمرارك معنا؛ اضغط «اشترك الآن» للاشتراك الشهري.'))
            try:send(tid,msg,expired_kb())
            except Exception:LOG.warning('expiry notice to %s failed',tid)
        set_expired_commands(tid,True)
        who,_=_who(tid)
        what='انتهى الاشتراك الشهري للعميل' if monthly and paid else 'انتهى رصيد العميل' if paid else 'انتهت تجربة العميل'
        _notify_admins(f'⏰ {what} {who} (ID: {tid})'+sent_note,tid=tid)


def send_customers(admin):
    """العملا الحاليين بس (مشتركين + في التجربة): رسالة ملخص + ملف إكسيل بالتفاصيل."""
    from common import trial_group
    with Session() as db:
        grp=_all_groups(db)
        cur=[t for t,g in grp.items() if g in ('paid','trial') and t not in ADMINS]
        custs={c.telegram_id:c for c in db.scalars(select(Customer).where(Customer.telegram_id.in_(cur))).all()} if cur else {}
        infos={i.telegram_id:i for i in db.scalars(select(CustomerInfo).where(CustomerInfo.telegram_id.in_(cur))).all()} if cur else {}
        phones=dict(db.execute(select(TrialPhone.telegram_id,TrialPhone.phone).where(TrialPhone.telegram_id.in_(cur))).all()) if cur else {}
        bought=set(db.scalars(select(CreditLedger.telegram_id).where(CreditLedger.telegram_id.in_(cur),
                   CreditLedger.kind.in_(('purchase','admin','month','month_admin')))).all()) if cur else set()
        rows=[]
        for tid in sorted(cur,key=lambda t:(custs[t].created_at or utcnow()) if t in custs else utcnow()):
            c=custs.get(tid);cr=db.get(Credit,tid);mu=monthly_until(db,tid);ci=infos.get(tid)
            name=' '.join(x for x in ((ci.first_name if ci else None),(ci.last_name if ci else None)) if x)
            rows.append([tid,('@'+c.username) if c and c.username else '',name,('+'+phones[tid]) if phones.get(tid) else '',
                         'مشترك' if grp[tid]=='paid' else 'في التجربة',
                         cr.balance if cr else 0,
                         mu.astimezone(NY).strftime('%Y-%m-%d %H:%M') if mu else '',
                         ((lambda u:('حتى '+u.astimezone(NY).strftime('%Y-%m-%d')) if u else '')(trial_window_until(db,tid)) if TRIAL_LEN_DAYS>0
                          else f'{cr.trial_wins}/{TRIAL_WINS}') if cr and cr.mode=='trial' else '',
                         trial_group(tid)+1 if grp[tid]=='trial' else '',
                         'نعم' if tid in bought else '',
                         c.created_at.astimezone(NY).strftime('%Y-%m-%d') if c and c.created_at else ''])
    if not rows:
        send(admin,'مفيش عملاء حاليين (مشتركين أو في التجربة).');return
    paid=sum(1 for r in rows if r[4]=='مشترك')
    head=f'👥 العملاء الحاليين: {len(rows)}\n💳 مشتركين: {paid} — 🎁 في التجربة: {len(rows)-paid}'
    data=_xlsx([('العملاء الحاليين',[['ID','اليوزر','الاسم','الموبايل','الحالة','الرصيد','الشهري حتى (نيويورك)',
                 'نجاحات التجربة','مجموعة التجربة','اشترى قبل كده','تاريخ الدخول']]+rows)])
    try:send_document(admin,data,f'safwa_current_customers_{datetime.now(NY):%Y-%m-%d}.xlsx',head)
    except Exception:
        LOG.exception('customers xlsx failed');send(admin,head)


def reset_customer(tid):
    """حذف العميل بالكامل (للتجارب): الحساب والرصيد والحركات والرقم والطلبات والرسايل."""
    from sqlalchemy import delete
    with Session.begin() as db:
        found=bool(db.get(Customer,tid))
        for model,col in ((Credit,Credit.telegram_id),(CreditLedger,CreditLedger.telegram_id),
                          (TrialPhone,TrialPhone.telegram_id),(Request,Request.telegram_id),
                          (Delivery,Delivery.telegram_id),(HistoricalDelivery,HistoricalDelivery.telegram_id),
                          (CustomerInfo,CustomerInfo.telegram_id),(MonthlySub,MonthlySub.telegram_id),(Customer,Customer.telegram_id)):
            db.execute(delete(model).where(col==tid))
    _PROFILE_SEEN.pop(tid,None)
    set_expired_commands(tid,False)
    return found


def contact(uid):
    """خدمة العملاء: زرار يفتح محادثة حساب الدعم، أو أي رسالة يكتبها العميل بتتحول للإدارة."""
    if not can_contact(uid):
        support_only_paid(uid);return
    expired=expired_state(uid)
    if SUPPORT_USERNAME:
        send(uid,'للتواصل مع خدمة عملاء الصفوة، اضغط الزر التالي لفتح المحادثة مع ممثلنا.',
             ([[SUBSCRIBE_BTN]]+support_kb()) if expired else support_kb()+MAIN_MENU)
    else:
        send(uid,'🎧 خدمة العملاء\nاكتب رسالتك هنا مباشرة وسيتم تحويلها إلى فريق الصفوة، وسنرد عليك في أقرب وقت.',
             [[SUBSCRIBE_BTN]] if expired else MAIN_MENU)


def send_premarket(uid):
    """آخر «نظرة قبل الافتتاح»: الشارت وتحته التعليق، زي القناة بالظبط."""
    import base64
    with Session() as db:
        p=db.scalars(select(PremarketPost).order_by(PremarketPost.id.desc()).limit(1)).first()
    if not p:
        send(uid,'تُنشر يوميًا قبل افتتاح السوق الأمريكي.',MAIN_MENU);return
    today=utcnow().astimezone(NY).strftime('%Y-%m-%d')
    cap=p.caption if p.day==today else 'ℹ️ هذه آخر نظرة منشورة، وستُنشر نظرة اليوم قبل افتتاح السوق.\n\n'+p.caption
    try:send_photo(uid,base64.b64decode(p.image_b64),cap[:1024],MAIN_MENU)
    except Exception:
        LOG.exception('premarket photo failed');send(uid,cap,MAIN_MENU)


AR_MONTHS=['يناير','فبراير','مارس','أبريل','مايو','يونيو','يوليو','أغسطس','سبتمبر','أكتوبر','نوفمبر','ديسمبر']


def mine(tid):
    """نتائج توصيات العميل في الشهر الحالي، بنفس شكل الحصاد: يوم بيوم + ملخص."""
    from common import is_replay
    from zoneinfo import ZoneInfo
    now=datetime.now(ZoneInfo('America/New_York'))
    month=now.strftime('%Y-%m')
    with Session() as db:
        c=db.get(Customer,tid)
        if not active(c):return 'التوصيات الخاصة متاحة للمشتركين النشطين فقط.'
        ids=list(db.scalars(select(Event.signal_id).join(Delivery,Delivery.event_id==Event.id)
                     .where(Delivery.telegram_id==tid,Event.kind=='open',Delivery.status=='sent',
                            Event.signal_id.like(f'{month}-%'))).all())
        rows=[]
        for sid in sorted(set(ids),key=lambda x:(x.split(':')[0],x.split(':')[2:4])):
            opened,last,pct=_status(db,sid)
            if not opened or is_replay(opened.payload):continue
            rows.append((sid,last.kind,pct))
    title=f'📊 نتائج توصياتك — {AR_MONTHS[now.month-1]} {now.year}'
    if not rows:return title+'\n\nلا توجد توصيات على حسابك هذا الشهر حتى الآن.'
    rank={'target4':-2,'target3':-1,'target2':0,'breakeven':1,'rest_closed':1,'target1':1,'eod':2,'exit_entry':2,'stop':3,'cancelled':5}
    w=l=0;rets=[];blocks=[]
    days=sorted({r[0].split(':')[0] for r in rows})
    for d in days:
        day_rows=[r for r in rows if r[0].startswith(d)]
        syms=[r[0].split(':')[1] for r in day_rows]
        lines=[]
        for sid,k,pct in sorted(day_rows,key=lambda r:(rank.get(r[1],4),r[0].split(':')[2:4])):
            sym=sid.split(':')[1];name=f"{sym} {':'.join(sid.split(':')[2:4])}" if syms.count(sym)>1 else sym
            p=f' ({pct:+.1f}%)' if pct is not None else ''
            if k=='target4':lines.append(f'✅ {name} — الهدف الرابع{p}');w+=1
            elif k=='target3':lines.append(f'✅ {name} — الهدف الثالث{p}');w+=1
            elif k=='target2':lines.append(f'✅ {name} — الهدف الثاني{p}');w+=1
            elif k in ('target1','breakeven','rest_closed'):lines.append(f'✅ {name} — الهدف الأول{p}');w+=1
            elif k=='stop':lines.append(f'❌ {name} — وقف خسارة{p}');l+=1
            elif k=='eod':lines.append(f'🔔 {name} — تم إغلاقها نهاية اليوم دون هدف أو وقف{p}')
            elif k=='exit_entry':lines.append(f'↩️ {name} — أُغلقت على سعر الشراء بعد تعديل التوصية (0.0%)');rets.append(0.0);continue
            elif k=='cancelled':lines.append(f'🚫 {name} — ملغية لعدم تفعيل سعر الشراء');continue
            elif k=='halted':lines.append(f'⏸️ {name} — تداول السهم متوقف{p}');continue
            else:lines.append(f'⏳ {name} — لم تصل إلى هدف أو وقف بعد');continue
            if pct is not None:rets.append(pct)
        try:dd=datetime.strptime(d,'%Y-%m-%d').strftime('%d/%m')
        except Exception:dd=d
        blocks.append(f'🗓️ {dd}\n'+'\n'.join(lines))
    summary=[]
    if w+l:summary.append(f'نسبة النجاح: {w/(w+l):.0%} ({w} من {w+l})')
    if rets:summary.append(f'متوسط العائد: {sum(rets)/len(rets):+.2f}%')
    text=title+'\n\n'+'\n\n'.join(blocks)+('\n\n'+'\n'.join(summary) if summary else '')
    if len(text)<=4000:return text
    # الشهر طويل: نبعته على كذا رسالة والملخص في الآخر
    chunk=title
    for b in blocks:
        if len(chunk)+len(b)+2>3900:
            send(tid,chunk);chunk=''
        chunk+=('\n\n' if chunk else '')+b
    return chunk+('\n\n'+'\n'.join(summary) if summary else '')


def _status(db,sid):
    """(حدث التوصية، آخر حالة، النسبة) لتوصية واحدة."""
    evs=db.scalars(select(Event).where(Event.signal_id==sid).order_by(Event.id)).all()
    opened=next((e for e in evs if e.kind=='open'),None)
    if not opened:return None,None,None
    last=next((e for e in reversed(evs) if e.kind in KIND_AR),opened)
    pct=(_pct(last.payload) or _pct_from_levels(opened.payload,last)) if last.kind in ('target1','target2','target3','target4','breakeven','stop','eod') else None
    if last.kind=='exit_entry':pct=0.0
    # بعد الهدف الأول: الكمية المتبقية اتقفلت (آخر اليوم أو بوقف متحرك) ← الصفقة انتهت، ونتيجتها المحتسبة الهدف الأول
    rest=next((e for e in reversed(evs) if e.kind in ('eod_rest','trail')),None)
    if rest and rest.id>last.id and last.kind=='target1':
        from types import SimpleNamespace
        last=SimpleNamespace(kind='rest_closed',payload=rest.payload,id=rest.id)
    # سهم متوقف عن التداول: الصفقة لسه مفتوحة، وأداءها لحد دلوقتي من آخر رسالة إيقاف
    halt=next((e for e in reversed(evs) if e.kind=='notice' and '⏸️' in (e.payload or '')),None)
    if halt and halt.id>last.id and last.kind in ('open','activated','target1'):
        from types import SimpleNamespace
        last=SimpleNamespace(kind='halted',payload=halt.payload,id=halt.id)
        pct=_pct(halt.payload)
    return opened,last,pct


SHORT_AR={'target4':'🏆 الهدف الرابع','target3':'🎯🎯🎯 الهدف الثالث','target2':'🎯🎯 الهدف الثاني','breakeven':'🔒 الهدف الأول ثم سعر الشراء','stop':'⛔ وقف الخسارة',
          'eod':'🔔 أُغلقت نهاية اليوم','cancelled':'🚫 ملغية لعدم التفعيل','rest_closed':'🎯 الهدف الأول ثم أُغلق الباقي',
          'exit_entry':'↩️ أُغلقت على سعر الشراء'}


def mine_today(tid):
    """رسالة واحدة: توصيات آخر جلسة (المفتوح بأرقامه، والمنتهي بنتيجته) + زرار لكل سهم يفتح تفاصيله."""
    from common import is_replay
    with Session() as db:
        c=db.get(Customer,tid)
        if not active(c):return 'التوصيات الخاصة متاحة للمشتركين النشطين فقط.'
        ids=list(db.scalars(select(Event.signal_id).join(Delivery,Delivery.event_id==Event.id)
                     .where(Delivery.telegram_id==tid,Event.kind=='open',Delivery.status=='sent')
                     .order_by(Event.id.desc()).limit(40)).all())
        if not ids:return 'لا توجد توصيات مستلمة على حسابك حتى الآن.'
        day=max(i.split(':')[0] for i in ids)
        todays=sorted({i for i in ids if i.startswith(day)},key=lambda x:x.split(':')[2:4])
        syms=[i.split(':')[1] for i in todays]
        opens,closed,buttons=[],[],[]
        for sid in todays:
            opened,last,pct=_status(db,sid)
            if not opened or is_replay(opened.payload):continue
            sym=sid.split(':')[1];hhmm=':'.join(sid.split(':')[2:4])
            name=f'{sym} {hhmm}' if syms.count(sym)>1 else sym
            buttons.append({'text':name,'callback_data':f'sig:{sid}'[:64]})
            k=last.kind
            if k in SHORT_AR:
                closed.append(f'🔷 {name} — {SHORT_AR[k]}'+(f' ({pct:+.2f}%)' if pct is not None else ''))
                continue
            o=opened.payload
            import re
            g=lambda pat:(re.search(pat+r':\s*([0-9.]+)',o or '') or [None,None])[1]
            e,t1,t2,sl=g(r'سعر (?:الدخول|الشراء)'),g('الهدف الأول'),g('الهدف الثاني'),g('وقف الخسارة')
            f=lambda x:x or '—'
            if k=='halted':
                line=f'🔷 {name} — ⏸️ تداول السهم متوقف'+(f' ({pct:+.2f}%)' if pct is not None else '')
            elif k=='target1':
                line=f'🔷 {name} — 🎯 حقق الهدف الأول ({pct:+.2f}%)\n     الباقي: هدف {f(t2)} | الوقف {f(sl)}' if pct is not None else \
                     f'🔷 {name} — 🎯 حقق الهدف الأول\n     الباقي: هدف {f(t2)} | الوقف {f(sl)}'
            else:
                wait=' ⏳ بانتظار التفعيل' if (k=='open' and '⏳' in (o or '')) else ''
                plan=db.scalar(select(Event.id).where(Event.signal_id==sid,Event.kind=='exit_plan'))
                if plan:
                    line=f'🔷 {name} — شراء {f(e)} | 📝 الخروج عند سعر الشراء | وقف {f(sl)}'
                else:
                    line=f'🔷 {name} — شراء {f(e)} | هدف {f(t1)} / {f(t2)} | وقف {f(sl)}{wait}'
            opens.append(line)
    try:d=datetime.strptime(day,'%Y-%m-%d').strftime('%d/%m')
    except Exception:d=day
    n=len(opens)+len(closed)
    parts=[f'📈 توصيات جلسة {d} — {_count(n,"توصية","توصيات")}']
    if opens:parts.append('🟢 مفتوحة الآن:\n'+'\n'.join(opens))
    if closed:parts.append('✅ انتهت:\n'+'\n'.join(closed))
    parts.append('اضغط على أي سهم لعرض التوصية كاملة 👇')
    kb=[buttons[i:i+3] for i in range(0,len(buttons),3)]+[[{'text':'⬅️ القائمة','callback_data':'menu'}]]
    send(tid,'\n\n'.join(parts)[:4000],kb)
    return None


def show_signal(tid,sid):
    """التوصية كاملة بشكلها الأصلي + حالتها دلوقتي."""
    with Session() as db:
        c=db.get(Customer,tid)
        if not active(c):return 'التوصيات الخاصة متاحة للمشتركين النشطين فقط.'
        got=db.scalar(select(Delivery.id).join(Event,Event.id==Delivery.event_id)
                      .where(Delivery.telegram_id==tid,Event.signal_id==sid,Event.kind=='open'))
        if not got:return 'هذه التوصية غير متاحة على حسابك.'
        opened,last,pct=_status(db,sid)
        if not opened:return 'لم أجد هذه التوصية.'
        label=KIND_AR.get(last.kind,last.kind)
        if last.kind=='open' and '⏳' in (opened.payload or ''):
            label='⏳ في انتظار التفعيل — لم ينزل السعر إلى سعر الشراء بعد'
        if last.kind in ('open','activated') and db.scalar(select(Event.id).where(Event.signal_id==sid,Event.kind=='exit_plan')):
            label+='\n📝 تعديل: الخروج عند سعر الشراء'
        text=(opened.payload or '')+f'\n\n📌 الحالة الآن: {label}'+(f' ({pct:+.2f}%)' if pct is not None else '')
    send(tid,text[:4000],[[{'text':'⬅️ توصياتي اليوم','callback_data':'today'}]])
    return None


def _who(tid):
    """اسم العميل للإدارة: الاسم + اسم المستخدم لو موجود + لغة التطبيق."""
    d=info(tid)
    if not d['name']:
        _fill_from_getchat(tid);d=info(tid)
    u=d['username']
    parts=[d['name'] or 'بدون اسم']
    parts.append(f'@{u}' if u else '(بدون اسم مستخدم)')
    extra=[]
    if d['lang']:extra.append('لغة التطبيق: '+LANG_AR.get(d['lang'].split('-')[0],d['lang']))
    if d['premium']:extra.append('⭐ بريميوم')
    if d['phone']:extra.append(f'📱 +{d["phone"]}')
    if d.get('whatsapp') and d['whatsapp']!=d['phone']:extra.append(f'💬 واتساب +{d["whatsapp"]}')
    label=' '.join(parts)+(' — '+'، '.join(extra) if extra else '')
    return label,u


def _utf16(s):
    return len(s.encode('utf-16-le'))//2


def _notify_admins(text,keyboard=None,tid=None):
    """لو فيه tid: اسم العميل في الرسالة بيبقى لينك يفتح حسابه، وزرار واتساب لو رقمه معانا."""
    ents=None
    if tid:
        keyboard=(keyboard or [])+[[{'text':'✉️ رد على العميل','callback_data':f'adm:msg:{tid}'},
                                    {'text':'👤 بطاقة العميل','callback_data':f'adm:c:{tid}'}]]
        d=info(tid)
        name=d['name']
        i=text.find(name) if name else -1
        if i>=0:
            ents=[{'type':'text_mention','offset':_utf16(text[:i]),'length':_utf16(name),'user':{'id':int(tid)}}]
        wa=d.get('whatsapp') or d['phone']
        if wa:
            keyboard=(keyboard or [])+[[{'text':'💬 واتساب العميل','url':f'https://wa.me/{wa}'}]]
    for admin in ADMINS:
        try:send(admin,text,keyboard,ents)
        except Exception:
            try:send(admin,text,keyboard)                     # لو اللينك اترفض نبعت من غيره
            except Exception:LOG.exception('Cannot notify admin')


PHONE_KB={'keyboard':[[{'text':'📱 مشاركة رقمي','request_contact':True}]],'resize_keyboard':True,'one_time_keyboard':True}
NO_KB={'remove_keyboard':True}


def _norm_phone(p):
    return ''.join(ch for ch in str(p or '') if ch.isdigit())


def ask_phone(tid):
    """التجربة بتتفعل برقم الموبايل: كل رقم تجربة واحدة بس."""
    send_markup(tid,'📱 لتفعيل التجربة المجانية، اضغط زر «📱 مشاركة رقمي» بالأسفل للتحقق من رقمك.\n'
                    'كل رقم موبايل له تجربة مجانية واحدة فقط.',PHONE_KB)


def on_contact(msg):
    """العميل شارك رقمه: نتأكد إنه رقمه هو، وإن الرقم ما خدش تجربة قبل كده، وبعدين نفعّل."""
    uid=msg['from']['id'];ct=msg.get('contact') or {}
    if ct.get('user_id')!=uid:
        send_markup(uid,'⚠️ من فضلك شارك رقمك أنت من زر «📱 مشاركة رقمي».',PHONE_KB);return
    phone=_norm_phone(ct.get('phone_number'))
    if len(phone)<8:
        send_markup(uid,'⚠️ تعذّر قراءة الرقم، حاول مرة أخرى.',PHONE_KB);return
    with Session.begin() as db:
        ci=db.get(CustomerInfo,uid)
        if not ci:ci=CustomerInfo(telegram_id=uid);db.add(ci)
        ci.phone=phone;ci.updated_at=utcnow()
        c=db.get(Customer,uid)
        contact_only=bool(c and (c.trial_used or eligible(db,uid)))
    expert=awaiting_wa(uid)
    if contact_only or expert:           # الرقم للتواصل بس (التجربة بتتفعّل لوحدها من غير رقم)
        send_markup(uid,('✅ شكرًا لك، سيتواصل معك الخبير على هذا الرقم.\n'
                         '💬 إذا كان رقم واتساب مختلفًا، اكتبه هنا مع كود الدولة، مثال: \u200e+201001234567')
                    if expert else '✅ شكرًا لك، سيتواصل معك فريق الصفوة على هذا الرقم.',NO_KB)
        send(uid,'اختر من القائمة:',expired_kb() if expired_state(uid) else MAIN_MENU)
        w,_=_who(uid)
        _notify_admins(('🧑‍💼 رقم تيليجرام لطلب متابعة مع خبير' if expert else '📱 عميل شارك رقمه للتواصل')
                       +f'\nالعميل: {w}\nالـ ID: {uid}\nالرقم: +{phone}',tid=uid)
        return
    with Session.begin() as db:
        owner=db.get(TrialPhone,phone)
        if owner and owner.telegram_id!=uid:
            used=True
        else:
            used=False
            if not owner:db.add(TrialPhone(phone=phone,telegram_id=uid))
    if used:
        send_markup(uid,'🙏 هذا الرقم استُخدم في تجربة مجانية من قبل.',NO_KB)
        send(uid,'يمكنك الاشتراك بباقات التوصيات من «💳 اشترك الآن».',subscribe_kb())
        w,_=_who(uid)
        _notify_admins(f'🚫 محاولة تجربة برقم مستخدم قبل كده\nالعميل: {w} (ID: {uid})\nالرقم: +{phone}',tid=uid)
        return
    send_markup(uid,'✅ تم التحقق من رقمك.',NO_KB)
    send(uid,auto_trial(uid,phone),MAIN_MENU)


_AWAIT_WA={}            # العملا اللي طلبوا خبير ومستنيين رقمهم: uid ← وقت الطلب


def awaiting_wa(uid):
    """العميل طلب خبير في آخر ٢٤ ساعة ولسه ما بعتش رقم واتساب (بيفضل شغال حتى بعد إعادة تشغيل البوت)."""
    if uid in _AWAIT_WA:return True
    from datetime import timedelta as _td
    with Session() as db:
        return bool(db.scalar(select(ExpertRequest.id).where(ExpertRequest.telegram_id==uid,ExpertRequest.whatsapp.is_(None),
                                                            ExpertRequest.created_at>=utcnow()-_td(hours=24)).limit(1)))


def handle_wa_text(uid,text):
    """لو العميل مستني يبعت رقم واتساب: الرقم الصح بيتحفظ، والغلط بنطلب تصحيحه. بيرجّع True لو اتعامل معاه."""
    num=wa_number(text)
    if num and awaiting_wa(uid):
        on_whatsapp(uid,num);return True
    digits=sum(ch.isdigit() for ch in text)
    if awaiting_wa(uid) and digits>=7 and digits>=len(text.replace(' ',''))*0.6:
        bad_whatsapp(uid);return True
    return False


def wa_number(text):
    """رقم واتساب بكود الدولة: لازم يبدأ بـ + أو 00، و٨–١٥ رقم. بيرجّع الأرقام بس أو None."""
    t=(text or '').strip().translate(str.maketrans('٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹','01234567890123456789'))
    for ch in ' -().\u200e\u200f\u202a\u202c':t=t.replace(ch,'')
    if t.startswith('00'):t='+'+t[2:]
    if not t.startswith('+'):return None
    d=t[1:]
    return d if d.isdigit() and 8<=len(d)<=15 and not d.startswith('0') else None


EXPERT_HEAD='💵 دولار واحد فقط لكل استشارة!'


def expert_request(uid):
    """استشارة خبير مدفوعة (1$): شرح الخدمة وزرار بيفتح صفحة الدفع على Whop."""
    head='🧑\u200d💼 استشر خبير الصفوة\n'
    text=(head+EXPERT_HEAD+'\n\n'
          'احصل على توجيه استثماري مخصص مباشرة من خبرائنا في سوق الأسهم.\n\n'
          'اسأل خبراءنا عن:\n'
          '📊 محفظتك الاستثمارية\n'
          '📈 أي سهم تملكه أو تنوي شراءه\n'
          '💰 استراتيجيتك الاستثمارية\n'
          '🌐 حالة السوق الحالية والفرص المتاحة\n\n'
          'اتخذ قرارات استثمارية أكثر وعيًا.\n'
          '👇 استشر خبيرًا الآن بدولار واحد فقط!')
    u16=lambda t:len(t.encode('utf-16-le'))//2
    ents=[{'type':'bold','offset':u16(head),'length':u16(EXPERT_HEAD)}]
    kb=[[{'text':'🧑\u200d💼 استشر خبيرًا — 1$','url':EXPERT_URL}],[{'text':'⬅️ القائمة','callback_data':'menu'}]]
    send(uid,text,kb,entities=ents)


def on_whatsapp(uid,num):
    """العميل كتب رقم واتساب بكود الدولة: بنحفظه مع طلب الخبير ونبلّغ الإدارة."""
    with Session.begin() as db:
        r=db.scalar(select(ExpertRequest).where(ExpertRequest.telegram_id==uid,ExpertRequest.whatsapp.is_(None))
                    .order_by(ExpertRequest.id.desc()).limit(1))
        if r:r.whatsapp=num
        else:db.add(ExpertRequest(telegram_id=uid,whatsapp=num))
    _AWAIT_WA.pop(uid,None)
    expired=expired_state(uid)
    send_markup(uid,'✅ شكرًا لك، سيتواصل معك الخبير على واتساب على هذا الرقم.',NO_KB)
    send(uid,'اختر من القائمة:',expired_kb() if expired else MAIN_MENU)
    who,_=_who(uid)
    _notify_admins(f'💬 رقم واتساب لطلب متابعة مع خبير\nالعميل: {who}\nالـ ID: {uid}\nواتساب: +{num}',
                   [[{'text':'💬 فتح واتساب','url':f'https://wa.me/{num}'}]],tid=uid)


def bad_whatsapp(uid):
    send_markup(uid,'⚠️ اكتب الرقم مع كود الدولة ويبدأ بعلامة + ، مثال: \u200e+201001234567\n'
                    'أو اضغط زر «📱 مشاركة رقمي» بالأسفل.',PHONE_KB)


def trial_phone(db,tid):
    return db.scalar(select(TrialPhone.phone).where(TrialPhone.telegram_id==tid))


def request_trial(tid):
    """زرار/أمر التجربة: لو الرقم لسه ما اتأكدش ← نطلب الرقم. لو اتأكد ← نفعّل."""
    with Session() as db:
        c=db.get(Customer,tid)
        if eligible(db,tid):return 'اشتراكك نشط بالفعل ✅'
        if c and c.trial_used:
            return 'لقد استخدمت التجربة المجانية من قبل 🙏\nإذا رغبت في الاستمرار معنا اضغط «💳 اشترك الآن».'
        phone=trial_phone(db,tid)
    if not phone:
        ask_phone(tid);return None
    return auto_trial(tid,phone)


def start_trial_now(tid):
    """تفعيل التجربة تلقائيًا (من غير رقم موبايل) لأي عميل عمره ما بدأها. بيرجّع True لو اتفعّلت دلوقتي."""
    if tid in ADMINS:return False
    with Session.begin() as db:
        c=db.get(Customer,tid)
        if not c or c.trial_used or eligible(db,tid):return False
        cr=db.get(Credit,tid)
        if cr and cr.mode!='none':return False
        start_trial(db,c)
        req=Request(telegram_id=tid,kind='trial',status='approved');req.decided_at=utcnow()
        db.add(req)
    set_expired_commands(tid,False)
    who,_=_who(tid)
    if os.environ.get('NOTIFY_TRIALS','0')=='1':   # رسالة للأدمن مع كل تجربة جديدة — مقفولة إلا لو المتغير = 1
        _notify_admins(f'🎁 تجربة مجانية اتفعّلت تلقائيًا\nالعميل: {who}\nالـ ID: {tid}',tid=tid)
    return True


WELCOME_TRIAL=(f'أهلًا بك في الصفوة 👑\n'
               f'🎁 تم تفعيل تجربتك المجانية تلقائيًا: ستصلك مجموعة من توصياتنا اليومية هنا فور صدورها حتى تحقيق {TRIAL_WINS} توصيات ناجحة '
               '(التوصية الناجحة = وصلت للهدف الأول).')
FIRST_PREOPEN=os.getenv('FIRST_PREOPEN','1')!='0'
PREOPEN_NOTE='\n⏰ تبدأ توصياتك مع أول توصيات قبل افتتاح السوق الأمريكي، ومن هناك تبدأ مدة التجربة.' if FIRST_PREOPEN else ''
if TRIAL_LEN_DAYS>0:
    WELCOME_TRIAL=(f'أهلًا بك في الصفوة 👑\n'
                   f'🎁 تم تفعيل تجربتك المجانية تلقائيًا لمدة {TRIAL_LEN_TXT}: ستصلك مجموعة من توصياتنا اليومية هنا فور صدورها.'+PREOPEN_NOTE)


def sample_harvest():
    """حصاد قصير للعميل الجديد: ٤ توصيات كسبانة + واحدة وقف خسارة، كل واحدة من يوم مختلف."""
    from common import is_replay
    with Session() as db:
        sids=list(db.scalars(select(Event.signal_id).where(Event.kind=='open').order_by(Event.id.desc()).limit(300)).all())
        seen,rows=set(),[]
        for sid in sids:
            if sid in seen:continue
            seen.add(sid)
            opened,last,pct=_status(db,sid)
            if not opened or is_replay(opened.payload) or pct is None:continue
            rows.append((sid.split(':')[0],sid.split(':')[1],last.kind,pct))
    wins,days=[],set()
    for pref in (('target4','target3'),('target2',),('target1','breakeven','rest_closed')):          # الهدف التاني الأول، وبعدين الأول
        for d,sym,k,pct in rows:
            if len(wins)>=4:break
            if k in pref and d not in days:
                wins.append((d,sym,k,pct));days.add(d)
    loss=next(((d,sym,k,pct) for d,sym,k,pct in rows if k=='stop' and d not in days),None) or \
         next(((d,sym,k,pct) for d,sym,k,pct in rows if k=='stop'),None)
    picked=sorted(wins+([loss] if loss else []))
    if not picked:return None
    lines=[]
    for d,sym,k,pct in picked:
        try:dd=datetime.strptime(d,'%Y-%m-%d').strftime('%d/%m')
        except Exception:dd=d
        what={'target4':'✅ {s} ({d}) — الهدف الرابع','target3':'✅ {s} ({d}) — الهدف الثالث','target2':'✅ {s} ({d}) — الهدف الثاني','target1':'✅ {s} ({d}) — الهدف الأول',
              'breakeven':'✅ {s} ({d}) — الهدف الأول','rest_closed':'✅ {s} ({d}) — الهدف الأول','stop':'❌ {s} ({d}) — وقف خسارة'}[k]
        lines.append(what.format(s=sym,d=dd)+f' ({pct:+.1f}%)')
    return '📊 حصاد بعض توصيات بوت الصفوة للسوق الأمريكي\n\n'+'\n'.join(lines)


AR_WDAYS=['الاثنين','الثلاثاء','الأربعاء','الخميس','الجمعة','السبت','الأحد']


def _fmt_wdate(d):
    return AR_WDAYS[d.astimezone(NY).weekday()]+' '+_fmt_date(d)


def trial_dates_lines(tid):
    """سطور مدة التجربة للعميل: تبدأ إمتى، وتنتهي إمتى، وأول توصية هتوصله إمتى."""
    if TRIAL_LEN_DAYS<=0:return ''
    with Session() as db:
        w=db.get(TrialWindow,tid)
    if not w:return ''
    st=w.started_at if w.started_at.tzinfo else w.started_at.replace(tzinfo=timezone.utc)
    en=w.until if w.until.tzinfo else w.until.replace(tzinfo=timezone.utc)
    lines=[f'📅 تبدأ: {_fmt_wdate(st)}'+(' (قبل افتتاح السوق الأمريكي)' if FIRST_PREOPEN else ''),f'📅 تنتهي: {_fmt_wdate(en)}']
    if st>utcnow()+timedelta(minutes=5):
        lines.append(f'⏳ ستصلك أول توصية يوم {_fmt_wdate(st)} مع توصيات ما قبل افتتاح السوق الأمريكي.')
    else:
        lines.append('ستصلك التوصيات الجديدة هنا فور صدورها.')
    return '\n'.join(lines)


def trial_welcome(tid):
    if TRIAL_LEN_DAYS<=0:return WELCOME_TRIAL
    d=trial_dates_lines(tid)
    return (f'أهلًا بك في الصفوة 👑\n🎁 تم تفعيل تجربتك المجانية لمدة {TRIAL_LEN_TXT}، وستصلك مجموعة من توصياتنا اليومية هنا.'
            +('\n'+d if d else ''))


def welcome_new(tid):
    """أول دخول: الحصاد الأول، ورسالة تفعيل التجربة في الآخر علشان تبقى قدام العميل."""
    try:
        h=sample_harvest()
        if h:send(tid,h)
    except Exception:LOG.exception('sample harvest failed')
    send(tid,trial_welcome(tid),MAIN_MENU)


def backfill_trials():
    """مرة واحدة عند التشغيل: أي عميل موجود عمره ما بدأ التجربة ← تتفعّل له ونبلّغه."""
    with Session() as db:
        ids=[c.telegram_id for c in db.scalars(select(Customer).where(Customer.trial_used==False)).all()]
    n=0
    for tid in ids:
        try:
            if start_trial_now(tid):
                n+=1
                try:welcome_new(tid)
                except Exception:LOG.warning('trial welcome to %s failed',tid)
                time.sleep(0.05)
        except Exception:LOG.exception('backfill trial %s failed',tid)
    if n:LOG.warning('Auto trial: activated for %s existing customers',n)


def auto_trial(tid,phone=''):
    """تفعيل التجربة (بعد التحقق من الرقم)، مرة واحدة بس لكل حساب ولكل رقم."""
    with Session.begin() as db:
        c=db.get(Customer,tid)
        if eligible(db,tid):
            return 'اشتراكك نشط بالفعل ✅'
        if c.trial_used:
            return 'لقد استخدمت التجربة المجانية من قبل 🙏\nإذا رغبت في الاستمرار معنا اضغط «💳 اشترك الآن».'
        if not phone or not trial_phone(db,tid):
            return 'لتفعيل التجربة المجانية يجب التحقق من رقم الموبايل أولًا.'
        start_trial(db,c)
        req=Request(telegram_id=tid,kind='trial',status='approved');req.decided_at=utcnow()
        db.add(req)
    who,_=_who(tid)
    _notify_admins(f'🎁 تم تفعيل تجربة مجانية تلقائيًا\nالعميل: {who}\nالـ ID: {tid}\nالرقم: +{phone}',tid=tid)
    if TRIAL_LEN_DAYS>0:
        d=trial_dates_lines(tid)
        return (f'🎉 تم تفعيل تجربتك المجانية لمدة {TRIAL_LEN_TXT}، وستصلك مجموعة من توصياتنا اليومية هنا.'
                +('\n'+d if d else '')+'\nوبعد انتهاء التجربة يمكنك الاشتراك من «💳 اشترك الآن».')
    return (f'🎉 تم تفعيل التجربة المجانية: ستصلك مجموعة من توصياتنا اليومية حتى تحقيق {TRIAL_WINS} توصيات ناجحة '
            '(التوصية الناجحة = وصلت للهدف الأول).\n'
            'ستصلك التوصيات الجديدة هنا فور صدورها.\n'
            'وبعد انتهاء التجربة يمكنك الاشتراك بباقات التوصيات من «💳 اشترك الآن».')


def subscribe_now(tid,monthly=False):
    """الاشتراك الآن: بيبعت للإدارة طلب تواصل واشتراك، والإدارة بتفعّل بعد الدفع."""
    with Session.begin() as db:
        existing=db.scalar(select(Request.id).where(Request.telegram_id==tid,Request.kind=='subscription',
                                                     Request.status=='pending'))
        if existing:
            rid,again=existing,True          # بنفكّر الإدارة بالطلب تاني
        else:
            req=Request(telegram_id=tid,kind='subscription');db.add(req);db.flush();rid,again=req.id,False
    who,u=_who(tid)
    kb=[[{'text':'✅ تفعيل الاشتراك','callback_data':f'approve:{rid}'},{'text':'❌ رفض','callback_data':f'reject:{rid}'}]]
    if monthly:kb.insert(0,[{'text':'📅 تفعيل الاشتراك الشهري','callback_data':f'grant:{rid}:m1'}])
    if u:kb.insert(0,[{'text':'💬 تواصل مع العميل','url':f'https://t.me/{u}'}])
    if not ADMINS:LOG.error('ADMIN_TELEGRAM_IDS فارغ — لن تصل طلبات الاشتراك لأحد')
    has_phone=bool(info(tid)['phone'])
    _notify_admins(f'💳 {"تذكير: " if again else ""}طلب {"اشتراك شهري" if monthly else "اشتراك"} وتواصل\nالعميل: {who}\nالـ ID: {tid}\nالطلب: #{rid}'
                   + ('' if u or has_phone else '\nℹ️ ليس له اسم مستخدم: اضغطي على اسمه لفتح حسابه، أو رُدّي عليه بأمر /r.'),kb,tid=tid)
    if again:
        msg='وصلنا طلبك من قبل ✅ وتم تذكير الفريق، وسنتواصل معك في أقرب وقت.'
    else:
        msg=('✅ وصل طلب الاشتراك، وسيتواصل معك فريق الصفوة هنا على تيليجرام في أقرب وقت لتوضيح تفاصيل الاشتراك والدفع.\n'
             'من فضلك لا ترسل بيانات بطاقتك داخل تليجرام.')
    if has_phone:
        return msg
    # زرار مشاركة الرقم (اختياري) تحت خانة الكتابة
    send_markup(tid,msg+'\n\n📱 إذا رغبت في التواصل معك على واتساب، اضغط زر «📱 مشاركة رقمي» بالأسفل (اختياري).',PHONE_KB)
    return None


def submit_request(tid,kind):
    return request_trial(tid) if kind=='trial' else subscribe_now(tid)


DAY_CHOICES=[10,20,30,50,100]          # عدد التوصيات (باقة = ١٠)


def _days(n):
    return _count(n,'توصية','توصيات')


def ask_days(actor,rid):
    """لما الإدارة تدوس «تفعيل الاشتراك»: البوت بيسأل المدة الأول، وما بيفعّلش غير بعد اختيارها."""
    if actor not in ADMINS:return 'غير مصرح'
    with Session() as db:
        req=db.get(Request,rid)
        if not req or req.status!='pending':return 'الطلب تمت معالجته أو غير موجود.'
        tid=req.telegram_id
        cr=db.get(Credit,tid)
        cur_line=(f'\nرصيده الحالي: {_count(cr.balance,"توصية","توصيات")}، والعدد الجديد هيتضاف عليه.'
                  if cr and cr.balance>0 else '')
    who,_=_who(tid)
    rows=[[{'text':'📅 اشتراك شهري','callback_data':f'grant:{rid}:m1'}]]
    for i in range(0,len(DAY_CHOICES),4):
        rows.append([{'text':_days(d),'callback_data':f'grant:{rid}:{d}'} for d in DAY_CHOICES[i:i+4]])
    rows.append([{'text':'❌ إلغاء','callback_data':'noop'}])
    return (f'⏳ تفعيل اشتراك الطلب #{rid}\nالعميل: {who} (ID: {tid}){cur_line}\n\nاختر عدد التوصيات المضافة لرصيده.\n'
            f'أو لعدد آخر أرسل: /sub {rid} عدد_التوصيات\nمثال: /sub {rid} 40'),rows


def decide(actor,action,rid,days=None):
    if actor not in ADMINS:return 'غير مصرح'
    if action=='approve' and days is None:
        return ask_days(actor,rid)
    with Session.begin() as db:
        req=db.get(Request,rid)
        if not req or req.status!='pending':return 'الطلب تمت معالجته أو غير موجود.'
        c=db.get(Customer,req.telegram_id)
        if action=='approve' and isinstance(days,str) and days.startswith('m'):
            months=int(days[1:] or 1)
            until=grant_month(db,req.telegram_id,f'request:{rid}',months,kind='month_admin')
            req.status='approved'
            notice=(f'✅ تم تفعيل اشتراكك الشهري في الصفوة حتى {_fmt_date(until)}.\n'
                    'ستصلك التوصيات الجديدة هنا فور صدورها. أهلًا بك 👑')
            admin_msg=f'✅ تم تفعيل الاشتراك الشهري للعميل {req.telegram_id} حتى {_fmt_date(until)}.'
        elif action=='approve':
            if req.kind=='trial' and (c.trial_used or active(c)):return 'التجربة غير متاحة لهذا الحساب.'
            # Subscription approval is a manual administrative attestation of external payment.
            bal=add_credits(db,req.telegram_id,days,f'request:{rid}',kind='purchase')
            req.status='approved'
            notice=(f'✅ تمت إضافة {_days(days)} إلى رصيدك في الصفوة. رصيدك الآن: {_days(bal)}.\n'
                    'ستصلك التوصيات الجديدة هنا فور صدورها. أهلًا بك 👑')
            admin_msg=f'✅ تمت إضافة {_days(days)} للعميل {req.telegram_id}. رصيده الآن: {_days(bal)}.'
        else:
            req.status='rejected';notice='تمت مراجعة طلب التفعيل، ولم تتم الموافقة عليه.'
            admin_msg='❌ تم رفض الطلب.'
        req.decided_at=utcnow();target=req.telegram_id
    if action=='approve':set_expired_commands(target,False)
    try:send(target,notice,MAIN_MENU if action=='approve' else None)
    except Exception:LOG.exception('Notification failed')
    return admin_msg

def interact(uid,username,data):
    ensure_user(uid,username)
    if data.startswith('approve:') or data.startswith('reject:'):
        action,rid=data.split(':',1)
        if not rid.isdigit():return 'طلب غير صحيح.'
        return decide(uid,action,int(rid))
    if data.startswith('grant:'):
        _,rid,days=(data.split(':')+['',''])[:3]
        if rid.isdigit() and days.startswith('m') and days[1:].isdigit():
            return decide(uid,'approve',int(rid),days)
        if not (rid.isdigit() and days.isdigit()):return 'طلب غير صحيح.'
        return decide(uid,'approve',int(rid),int(days))
    if data=='noop':return 'تم الإلغاء، ولم يُفعَّل أي شيء.'
    if data.startswith('reset:') and uid in ADMINS:
        tid=int(data.split(':',1)[1])
        return f'🗑️ تم حذف العميل {tid} بالكامل. يقدر يبدأ من الأول كأنه جديد.' if reset_customer(tid) else 'العميل غير موجود.'
    if data=='request:trial':return 'تجربتك المجانية مفعّلة تلقائيًا ✅'
    if data=='request:subscription':return submit_request(uid,'subscription')
    if data=='request:monthly':return subscribe_now(uid,monthly=True)
    if data=='mine':return mine(uid)
    if data=='today':return mine_today(uid)
    if data.startswith('sig:'):return show_signal(uid,data[4:])
    if data=='menu':send(uid,'اختر من القائمة:',MAIN_MENU);return None
    if data=='perf':return 'تم إلغاء هذه الخدمة.'
    if data=='account':return account(uid)
    return 'اختر من القائمة.'

# ======================= لوحة الإدارة =======================
# كل حاجة بالأزرار: العملاء، البحث، رسالة لعميل، رسالة جماعية، تفعيل شهر، إضافة توصيات، إيقاف، حذف
_ADMIN_STATE={}          # admin_id ← {'mode':'msg'|'search'|'bcast_wait'|'bcast_ready', ...}
PAGE=10
GROUPS={'all':'كل العملاء','paid':'المشتركون الحاليون','trial':'في التجربة المجانية','expired':'المنتهي اشتراكهم',
        'new':'لم يبدأوا بعد'}
ADMIN_COMMANDS=[{'command':'admin','description':'لوحة الإدارة'},{'command':'customers','description':'ملف العملاء'},
                {'command':'queue','description':'حالة رسائل آخر التوصيات'},{'command':'start','description':'البداية'}]


def admin_menu():
    return [[{'text':'👥 العملاء','callback_data':'adm:groups'},{'text':'🔎 بحث عن عميل','callback_data':'adm:search'}],
            [{'text':'📣 رسالة جماعية','callback_data':'adm:bcast'}],
            [{'text':'📄 ملف العملاء','callback_data':'adm:csv'},{'text':'📬 حالة الرسائل','callback_data':'adm:queue'}],
            [{'text':'📊 تقرير التوصيات (إكسيل)','callback_data':'adm:sigrep'},{'text':'📋 تقرير التجربة النهارده','callback_data':'adm:trialday'}],
            [{'text':'📈 ملخص توصيات النهارده','callback_data':'adm:today'},{'text':'🎁 التجارب الجديدة النهارده','callback_data':'adm:newtrials'}],
            [{'text':'❓ كل الأوامر','callback_data':'adm:help'},{'text':'🟢 العملاء الأونلاين','callback_data':'adm:online'}]]


def show_admin_menu(uid):
    _ADMIN_STATE.pop(uid,None)
    send(uid,'🛠️ لوحة إدارة الصفوة\nاختاري من الأزرار:',admin_menu())


def _ack(payload):
    """رد على ضغطة الزرار — لو اتأخر (التحديث فضل مستني) تيليجرام بيرفضه، فنكمّل عادي من غير ما الأمر يقع."""
    try:call('answerCallbackQuery',payload)
    except Exception as e:LOG.info('callback ack skipped: %s',str(e)[:80])


def _ok_bulk(tid,c,mon,hold):
    """نفس eligible() بالظبط بس من بيانات متحمّلة مرة واحدة."""
    if TRIAL_LEN_DAYS>0:return tid in mon or bool(c and (c.balance>0 or (c.mode=='trial' and tid in hold)))
    return tid in mon or bool(c and (c.balance>0 or (c.mode=='trial' and (c.trial_wins<TRIAL_WINS or tid in hold))))


def _bulk_state(db):
    now=utcnow()
    cr={c.telegram_id:c for c in db.scalars(select(Credit)).all()}
    mon=set()
    for m in db.scalars(select(MonthlySub)).all():
        u=m.until if m.until.tzinfo else m.until.replace(tzinfo=timezone.utc)
        st=m.started_at and (m.started_at if m.started_at.tzinfo else m.started_at.replace(tzinfo=timezone.utc))
        if u>now and not (st and st>now):mon.add(m.telegram_id)
    if TRIAL_LEN_DAYS>0:     # التجربة بالمدة: hold = اللي مدة تجربتهم لسه سارية
        hold=set()
        for w in db.scalars(select(TrialWindow)).all():
            u=w.until if w.until.tzinfo else w.until.replace(tzinfo=timezone.utc)
            if u>now:hold.add(w.telegram_id)
        return cr,mon,hold
    hold=set(db.scalars(select(TrialHold.telegram_id).where(TrialHold.hold==True)).all()) if TRIAL_MIN_RETURN>0 else set()
    return cr,mon,hold


def _all_groups(db):
    """مجموعة كل العملا مرة واحدة (٤ استعلامات بس بدل آلاف): {tid: 'paid'|'trial'|'expired'|'new'}."""
    cr,mon,hold=_bulk_state(db)
    out={}
    for tid in db.scalars(select(Customer.telegram_id)).all():
        c=cr.get(tid);mode=c.mode if c else 'none'
        ok=_ok_bulk(tid,c,mon,hold)
        out[tid]=('paid' if ok and (mode=='paid' or tid in mon) else 'trial' if ok and mode=='trial'
                  else 'new' if mode=='none' else 'expired')
    return out


def _group_of(db,c):
    cr=db.get(Credit,c.telegram_id)
    mode=cr.mode if cr else 'none'
    ok=eligible(db,c.telegram_id)
    if ok and (mode=='paid' or monthly_until(db,c.telegram_id)):return 'paid'
    if ok and mode=='trial':return 'trial'
    if mode=='none':return 'new'
    return 'expired'


GROUP_ICON={'paid':'💳','trial':'🎁','expired':'⛔','new':'🆕'}


def _label(db,c):
    ci=db.get(CustomerInfo,c.telegram_id)
    name=' '.join(x for x in ((ci.first_name if ci else None),(ci.last_name if ci else None)) if x)
    lab=name or (f'@{c.username}' if c.username else str(c.telegram_id))
    return lab[:28]


HIDE_OLD_TRIAL_DAYS=float(os.getenv('HIDE_OLD_TRIAL_DAYS','3'))   # اللي تجربتهم خلصت من أكتر من كده ما يظهروش في الإدارة والتقارير (0 = يظهروا)


def _trial_ended_map(db,grp=None):
    """{tid: وقت انتهاء التجربة} لعملاء التجربة اللي تجربتهم خلصت وما اشتروش.
    وقت الانتهاء = آخر عرض/رسالة نهاية التجربة، وإلا آخر توصية ناجحة في التجربة."""
    grp=grp if grp is not None else _all_groups(db)
    exp={t for t,g in grp.items() if g=='expired'}
    if not exp:return {}
    trial={c.telegram_id for c in db.scalars(select(Credit).where(Credit.mode=='trial')).all()}&exp
    bought=set(db.scalars(select(CreditLedger.telegram_id).where(CreditLedger.kind.in_(('purchase','admin','month','month_admin')))).all())
    cand=trial-bought
    if not cand:return {}
    ended={}
    for t,k,d in db.execute(select(CreditLedger.telegram_id,CreditLedger.kind,CreditLedger.created_at)
                            .where(CreditLedger.kind.in_(('trial_offer','trial_win')))).all():
        if t not in cand or not d:continue
        d=_aw(d);cur=ended.get(t)
        if k=='trial_offer':                      # العرض بيتبعت لحظة ما التجربة خلصت ← هو الأدق
            if not cur or cur[0]!='o' or d>cur[1]:ended[t]=('o',d)
        elif not cur or (cur[0]=='w' and d>cur[1]):ended[t]=('w',d)
    return {t:d for t,(_,d) in ended.items()}


def _old_trials(db,grp=None):
    """عملاء التجربة اللي تجربتهم خلصت من أكتر من HIDE_OLD_TRIAL_DAYS يوم وما اشتروش — بيتخفوا من شاشات الإدارة والتقارير."""
    if HIDE_OLD_TRIAL_DAYS<=0:return set()
    lim=utcnow()-timedelta(days=HIDE_OLD_TRIAL_DAYS)
    return {t for t,d in _trial_ended_map(db,grp).items() if d<lim}


def _members(group,include_old=False):
    with Session() as db:
        out=[]
        blocked=blocked_ids(db)
        grp=_all_groups(db)
        old=set() if include_old else _old_trials(db,grp)
        infos={i.telegram_id:i for i in db.scalars(select(CustomerInfo)).all()}
        for c in db.scalars(select(Customer).order_by(Customer.created_at.desc())).all():
            if c.telegram_id in ADMINS or c.telegram_id in old:continue
            g=grp.get(c.telegram_id,'new')
            if group not in ('all',g):continue
            ci=infos.get(c.telegram_id)
            name=' '.join(x for x in ((ci.first_name if ci else None),(ci.last_name if ci else None)) if x)
            lab=(name or (f'@{c.username}' if c.username else str(c.telegram_id)))[:28]
            out.append((c.telegram_id,lab,g,c.telegram_id in blocked))
    return out


def admin_groups():
    with Session() as db:
        cnt={}
        grp=_all_groups(db);old=_old_trials(db,grp)
        for tid,g in grp.items():
            if tid in ADMINS or tid in old:continue
            cnt[g]=cnt.get(g,0)+1
    total=sum(cnt.values())
    rows=[[{'text':f'👥 الكل ({total})','callback_data':'adm:list:all:0'}]]
    for g in ('paid','trial','expired','new'):
        rows.append([{'text':f'{GROUP_ICON[g]} {GROUPS[g]} ({cnt.get(g,0)})','callback_data':f'adm:list:{g}:0'}])
    rows.append([{'text':'⬅️ القائمة','callback_data':'adm:menu'}])
    return 'اختاري المجموعة:',rows


def admin_list(group,page):
    mem=_members(group)
    if not mem:return f'لا يوجد عملاء في «{GROUPS[group]}».',[[{'text':'⬅️ رجوع','callback_data':'adm:groups'}]]
    pages=(len(mem)-1)//PAGE+1
    page=max(0,min(page,pages-1))
    rows=[[{'text':f'{GROUP_ICON[g]} {lab}'+(' 🚫' if bl else ''),'callback_data':f'adm:c:{tid}'}]
          for tid,lab,g,bl in mem[page*PAGE:(page+1)*PAGE]]
    nav=[]
    if page>0:nav.append({'text':'◀️ السابق','callback_data':f'adm:list:{group}:{page-1}'})
    if page<pages-1:nav.append({'text':'التالي ▶️','callback_data':f'adm:list:{group}:{page+1}'})
    if nav:rows.append(nav)
    rows.append([{'text':f'📣 رسالة لكل «{GROUPS[group]}»','callback_data':f'adm:bg:{group}'}])
    rows.append([{'text':'⬅️ رجوع','callback_data':'adm:groups'}])
    return f'{GROUPS[group]}: {len(mem)} عميل — صفحة {page+1} من {pages}\nاضغطي على العميل لفتح بطاقته.',rows


def admin_card(admin,tid):
    _fill_from_getchat(tid)
    d=info(tid)
    with Session() as db:
        c=db.get(Customer,tid)
        if not c:return 'العميل غير موجود.',[[{'text':'⬅️ القائمة','callback_data':'adm:menu'}]]
        g=_group_of(db,c)
        cr=db.get(Credit,tid)
        mu=monthly_until(db,tid)
        blocked=tid in blocked_ids(db)
        joined=c.created_at.astimezone(NY).strftime('%Y-%m-%d') if c.created_at else '—'
        tu=trial_window_until(db,tid) if TRIAL_LEN_DAYS>0 else None
    lines=[f'👤 {d["name"] or "بدون اسم"}',
           f'الـ ID: {tid}',
           f'اسم المستخدم: {"@"+d["username"] if d["username"] else "—"}',
           f'الحالة: {GROUP_ICON[g]} {GROUPS[g]}'+(' — 🚫 حاظر البوت' if blocked else ''),
           f'الاشتراك الشهري: {"حتى "+_fmt_date(mu) if mu else "—"}',
           f'رصيد التوصيات: {cr.balance if cr else 0}',
           (f'التجربة: حتى {_fmt_date(tu)}' if tu else 'التجربة: —') if TRIAL_LEN_DAYS>0 and cr and cr.mode=='trial' else
           f'التجربة: {cr.trial_wins}/{TRIAL_WINS}' if cr and cr.mode=='trial' else 'التجربة: —',
           f'عرض تمديد الأسبوع: {week_offer_status(tid) or "ما اتبعتش"}',
           f'الرقم: {"+"+d["phone"] if d["phone"] else "—"}',
           f'لغة التطبيق: {LANG_AR.get((d["lang"] or "").split("-")[0],d["lang"] or "—")}',
           f'تاريخ الدخول: {joined}']
    body='\n'.join(lines)
    ents=None
    if d['name']:
        ents=[{'type':'text_mention','offset':_utf16(body[:body.find(d['name'])]),'length':_utf16(d['name']),'user':{'id':tid}}]
    kb=[[{'text':'✉️ إرسال رسالة','callback_data':f'adm:msg:{tid}'},{'text':'📊 توصياته (إكسيل)','callback_data':f'adm:sigrep:{tid}'}],
        [{'text':'📅 تفعيل/تجديد شهر','callback_data':f'adm:month:{tid}'},{'text':'🗓️ تمديد أسبوع','callback_data':f'adm:week:{tid}'}],
        [{'text':'➕ 10 توصيات','callback_data':f'adm:addq:{tid}:10'},{'text':'➕ 20 توصية','callback_data':f'adm:addq:{tid}:20'}],
        [{'text':'⛔ إيقاف الاشتراك','callback_data':f'adm:stop:{tid}'},{'text':'🗑️ حذف العميل','callback_data':f'adm:del:{tid}'}]]
    wa=d.get('whatsapp') or d['phone']
    if wa:kb.append([{'text':'💬 واتساب','url':f'https://wa.me/{wa}'}])
    if d['username']:kb.append([{'text':'💬 فتح المحادثة','url':f'https://t.me/{d["username"]}'}])
    kb.append([{'text':'⬅️ العملاء','callback_data':'adm:groups'},{'text':'🏠 القائمة','callback_data':'adm:menu'}])
    try:send(admin,body,kb,ents)
    except Exception:send(admin,body,kb)
    return None


def _confirm(text,yes,back):
    return text,[[{'text':'✅ تأكيد','callback_data':yes},{'text':'❌ إلغاء','callback_data':back}]]


def admin_do_month(admin,tid,n=1):
    with Session.begin() as db:
        c=db.get(Customer,tid)
        if not c:return 'العميل غير موجود.'
        until=grant_month(db,tid,f'admin_month:{utcnow().isoformat()}',n,kind='month_admin')
        c.status='active'
    set_expired_commands(tid,False)
    try:send(tid,f'✅ تم تفعيل اشتراكك الشهري في الصفوة حتى {_fmt_date(until)}.\nستصلك التوصيات الجديدة هنا فور صدورها 👑',MAIN_MENU)
    except Exception:pass
    return f'✅ الاشتراك الشهري للعميل {tid} ساري حتى {_fmt_date(until)}.'


def admin_do_week(admin,tid):
    from common import grant_days
    with Session.begin() as db:
        c=db.get(Customer,tid)
        if not c:return 'العميل غير موجود.'
        until=grant_days(db,tid,f'admin_week:{utcnow().isoformat()}',7,kind='week_admin')
        c.status='active'
    set_expired_commands(tid,False)
    try:send(tid,f'✅ تم تمديد اشتراكك في الصفوة أسبوعًا حتى {_fmt_date(until)}.\nستصلك التوصيات الجديدة هنا فور صدورها 👑',MAIN_MENU)
    except Exception:pass
    return f'✅ اشتراك العميل {tid} اتمد أسبوع، وساري حتى {_fmt_date(until)}.'


def admin_do_add(admin,tid,n):
    with Session.begin() as db:
        c=db.get(Customer,tid)
        if not c:return 'العميل غير موجود.'
        bal=add_credits(db,tid,n,f'admin:{utcnow().isoformat()}',kind='admin')
        ok=eligible(db,tid);c.status='active' if ok else 'expired'
    set_expired_commands(tid,not ok)
    try:send(tid,f'✅ رصيدك في الصفوة الآن: {_days(bal)}.',MAIN_MENU)
    except Exception:pass
    return f'✅ رصيد العميل {tid} الآن: {_days(bal)}.'


def admin_do_stop(admin,tid):
    with Session.begin() as db:
        c=db.get(Customer,tid)
        if not c:return 'العميل غير موجود.'
        cr=credit(db,tid);cr.balance=0
        if cr.mode=='trial':cr.trial_wins=TRIAL_WINS;release_trial_hold(db,tid)
        stop_month(db,tid)
        c.status='expired' if cr.mode!='none' else c.status
    set_expired_commands(tid,True)
    return f'⛔ تم إيقاف اشتراك العميل {tid}.'


def _deliver_admin_msg(target,msg):
    """رسالة الإدارة للعميل: النص بعنوان «رسالة من فريق الصفوة»، والصورة/الملف بتتنسخ زي ما هي."""
    text=(msg.get('text') or '').strip()
    if text:
        send(target,f'📩 رسالة من فريق الصفوة:\n{text}')
    else:
        call('copyMessage',{'chat_id':target,'from_chat_id':msg['chat']['id'],'message_id':msg['message_id']})


def _norm_ar(t):
    """للبحث بس: يشيل التطويل والتشكيل والمسافات ويوحّد أ/إ/آ←ا و ى←ي و ة←ه."""
    t=re.sub(r'[\u0640\u064B-\u065F\u0670\s]','',(t or '').lower())
    return t.translate(str.maketrans({'أ':'ا','إ':'ا','آ':'ا','ى':'ي','ة':'ه'}))


def _search(q):
    q=q.strip().lstrip('@').lower()
    qd=''.join(ch for ch in q if ch.isdigit())
    qn=_norm_ar(q)
    out=[]
    with Session() as db:
        infos={i.telegram_id:i for i in db.scalars(select(CustomerInfo)).all()}
        grp=_all_groups(db)             # البحث عن عميل بعينه بيلاقي كمان اللي تجربتهم خلصت من زمان (مخفيين من القوايم بس)
        for c in db.scalars(select(Customer)).all():
            ci=infos.get(c.telegram_id)
            hay=' '.join(str(x) for x in (c.telegram_id,c.username or '',ci.first_name if ci else '',ci.last_name if ci else '',
                                         ci.phone if ci else '') if x).lower()
            if q in hay or (qn and qn in _norm_ar(hay)) or (len(qd)>=4 and qd in hay.replace(' ','')):
                out.append((c.telegram_id,_label(db,c),grp.get(c.telegram_id,'new')))
            if len(out)>=20:break
    return out


def admin_input(uid,msg):
    """الرسالة اللي الإدارة بتكتبها بعد ما تدوس زرار (رسالة لعميل، بحث، رسالة جماعية). True لو اتعاملنا معاها."""
    st=_ADMIN_STATE.get(uid)
    if not st:return False
    text=(msg.get('text') or '').strip()
    if text.startswith('/'):
        _ADMIN_STATE.pop(uid,None);return False
    if st['mode']=='msg':
        tid=st['tid'];_ADMIN_STATE.pop(uid,None)
        w,_=_who(tid)
        try:
            _deliver_admin_msg(tid,msg)
            send(uid,f'✅ تم الإرسال إلى {w}',[[{'text':'✉️ رسالة أخرى لنفس العميل','callback_data':f'adm:msg:{tid}'}],
                                               [{'text':'👤 بطاقة العميل','callback_data':f'adm:c:{tid}'},{'text':'🏠 القائمة','callback_data':'adm:menu'}]])
        except Exception as exc:
            if any(m in str(exc) for m in BLOCK_MARKS):mark_blocked(tid)
            send(uid,f'لم يتم الإرسال: {str(exc)[:150]}',[[{'text':'🏠 القائمة','callback_data':'adm:menu'}]])
        return True
    if st['mode']=='search':
        _ADMIN_STATE.pop(uid,None)
        res=_search(text)
        if not res:
            send(uid,'لا توجد نتائج. جرّبي جزءًا من الاسم أو اسم المستخدم أو الرقم أو الـ ID.',
                 [[{'text':'🔎 بحث جديد','callback_data':'adm:search'},{'text':'🏠 القائمة','callback_data':'adm:menu'}]])
        else:
            rows=[[{'text':f'{GROUP_ICON[g]} {lab}','callback_data':f'adm:c:{tid}'}] for tid,lab,g in res]
            rows.append([{'text':'🔎 بحث جديد','callback_data':'adm:search'},{'text':'🏠 القائمة','callback_data':'adm:menu'}])
            send(uid,f'نتائج البحث ({len(res)}):',rows)
        return True
    if st['mode']=='bcast_wait':
        n=len([m for m in _members(st['group'],include_old=True) if not m[3]])
        _ADMIN_STATE[uid]={'mode':'bcast_ready','group':st['group'],'msg':msg}
        send(uid,f'📣 هتتبعت الرسالة دي لـ {n} عميل ({GROUPS[st["group"]]}).\nمتأكدة؟',
             [[{'text':'✅ إرسال للكل','callback_data':'adm:bsend'},{'text':'❌ إلغاء','callback_data':'adm:cancel'}]])
        return True
    return False


def admin_broadcast(uid):
    st=_ADMIN_STATE.pop(uid,None)
    if not st or st.get('mode')!='bcast_ready':return 'لا توجد رسالة جاهزة للإرسال.'
    targets=[m[0] for m in _members(st['group'],include_old=True) if not m[3]]
    send(uid,f'⏳ جاري الإرسال إلى {len(targets)} عميل...')
    ok=fail=0
    for tid in targets:
        try:
            _deliver_admin_msg(tid,st['msg']);ok+=1
        except Exception as exc:
            fail+=1
            if any(m in str(exc) for m in BLOCK_MARKS):mark_blocked(tid)
        time.sleep(0.05)
    return f'✅ تم الإرسال: {ok}' + (f'\n⚠️ لم يصل: {fail} (غالبًا حظروا البوت)' if fail else '')


ADMIN_HELP=('📖 أوامر الإدارة (كلها موجودة كأزرار في /admin):\n\n'
            '/admin — لوحة الإدارة\n'
            '/customers — ملف العملاء\n'
            '/queue — حالة رسائل آخر التوصيات\n'
            '/who ID — بيانات عميل\n'
            '/r ID الرسالة — رسالة لعميل\n'
            '/month ID [شهور] — تفعيل/تجديد الاشتراك الشهري\n'
            '/period ID من لحد — اشتراك لفترة محددة (التواريخ YYYY-MM-DD)\n'
            '/fix السهم السعر [YYYY-MM-DD] — تصحيح سعر إغلاق توصية اتقفلت على سعر غلط\n'
            '/gift2027 — هدية السنة الجديدة: أسبوع مجاني لكل العملاء (بتأكيد)\n'
            '/syncprofile — يحدّث وصف البوت وأوامره على تيليجرام ويبعتلك النتيجة\n'
            '/day [YYYY-MM-DD] — ملخص توصيات اليوم وأداءها لحد دلوقتي (من غير تاريخ = النهارده)\n'
            '/online — عدد العملاء الأونلاين دلوقتي (اللي استخدموا البوت آخر 5 دقايق) وتفاصيلهم\n'
            '/newtrials [YYYY-MM-DD] — عدد التجارب الجديدة النهارده لحد دلوقتي (بتوقيت القاهرة)\n'
            '/trialday [YYYY-MM-DD] — تقرير عملاء التجربة ليوم: كل عميل أخد كام توصية ونتيجة يومه (بيتبعت لوحده 4:20 بعد القفلة)\n'
            '/weekoffer [أيام] — عرض تمديد التجربة أسبوع للي تجربتهم خلصت ولسه ما اشتركوش (من غير رقم = الكل)\n'
            '/trialreopen [حد العائد] [preview] — تجربة إضافية للي تجربتهم خلصت وعائدهم أقل من الحد (preview = معاينة من غير إرسال)\n'
            '/trialoffer [أيام] — عرض الاشتراك للي تجربتهم خلصت آخر N يوم (افتراضي 2) ولسه ما اشتركوش\n'
            '/halted السهم آخر_سعر [YYYY-MM-DD] — توصية اتقفلت غلط وسهمها متوقف: ترجع مفتوحة لحد ما التداول يرجع\n'
            '/add ID عدد — إضافة توصيات للرصيد\n'
            '/set ID عدد — تحديد الرصيد (0 = إيقاف كل الاشتراك)\n'
            '/sub رقم_الطلب عدد — تفعيل طلب اشتراك بعدد توصيات\n'
            '/countries — العملاء حسب الدولة (من رقم الموبايل) + ملف إكسيل\n'
            '/trialresults [أيام] — رسالة نتيجة التجربة + زرار التمديد لكل اللي تجربتهم خلصت (مرة لكل عميل)\n'
            '/reset ID — حذف العميل بالكامل\n'
            '/purge_replay — حذف رسائل الإعادات القديمة')


def admin_callback(uid,data):
    """أزرار الإدارة. بترجّع (نص، أزرار) أو نص أو None لو الدالة بعتت بنفسها."""
    p=data.split(':')
    a=p[1] if len(p)>1 else ''
    if a=='menu':show_admin_menu(uid);return None
    if a=='cancel':_ADMIN_STATE.pop(uid,None);return 'تم الإلغاء.',admin_menu()
    if a=='groups':return admin_groups()
    if a=='list':return admin_list(p[2],int(p[3]))
    if a=='c':return admin_card(uid,int(p[2]))
    if a=='custmenu':send(uid,'قائمة العميل كما يراها العملاء:',MAIN_MENU);return None
    if a=='help':return ADMIN_HELP,[[{'text':'🏠 القائمة','callback_data':'adm:menu'}]]
    if a=='csv':send_customers(uid);return None
    if a=='online':
        if len(p)>2:return online_details(ONLINE_MIN if p[2]=='d' else 60)
        return online_text()
    if a=='newtrials':send(uid,new_trials_text());return None
    if a=='today':
        if len(p)>3 and p[2]=='prev':
            with Session() as db:d=_last_signal_day(db,p[3])
            if not d:return 'مفيش أيام توصيات قبل كده.',[[{'text':'🏠 القائمة','callback_data':'adm:menu'}]]
            return day_summary(d)
        return day_summary(p[2] if len(p)>2 and re.fullmatch(r'\d{4}-\d{2}-\d{2}',p[2]) else None)
    if a=='gift':
        send(uid,'⏳ بيبعت الهدية في الخلفية... هيوصلك تقرير لما يخلص.');gift_send_all(uid);return None
    if a=='trres':
        d=int(p[2]) if len(p)>2 and p[2].isdigit() else 0
        trial_results_send_all(uid,d or None);return None
    if a=='trialday':
        send(uid,'⏳ بيجهّز التقرير...');trial_day_report(uid);return None
    if a=='sigrep':
        send(uid,'⏳ بيجهّز التقرير...');send_signals_report(uid,int(p[2]) if len(p)>2 and p[2].isdigit() else None);return None
    if a=='queue':
        with Session() as db:
            evs=list(db.scalars(select(Event).order_by(Event.id.desc()).limit(6)).all())
            lines=['📬 آخر الرسائل:']
            for ev in evs:
                ds=list(db.scalars(select(Delivery).where(Delivery.event_id==ev.id)).all())
                st={}
                for d in ds:st[d.status]=st.get(d.status,0)+1
                lines.append(f'\n{ev.symbol} — {ev.kind}: '+(', '.join(f'{k} {v}' for k,v in st.items()) or 'لا أحد'))
        return '\n'.join(lines)[:4000],[[{'text':'🏠 القائمة','callback_data':'adm:menu'}]]
    if a=='search':
        _ADMIN_STATE[uid]={'mode':'search'}
        return '🔎 اكتبي جزءًا من اسم العميل، أو اسم المستخدم، أو رقمه، أو الـ ID:',[[{'text':'❌ إلغاء','callback_data':'adm:cancel'}]]
    if a=='msg':
        tid=int(p[2]);w,_=_who(tid)
        _ADMIN_STATE[uid]={'mode':'msg','tid':tid}
        return (f'✉️ اكتبي الرسالة اللي هتتبعت لـ {w}\n(ممكن تبعتي صورة أو ملف كمان)',
                [[{'text':'❌ إلغاء','callback_data':'adm:cancel'}]])
    if a=='bcast':
        rows=[[{'text':f'{GROUP_ICON.get(g,"👥")} {GROUPS[g]}','callback_data':f'adm:bg:{g}'}] for g in ('all','paid','trial','expired','new')]
        rows.append([{'text':'⬅️ القائمة','callback_data':'adm:menu'}])
        return '📣 لمين الرسالة الجماعية؟',rows
    if a=='bg':
        g=p[2];n=len([m for m in _members(g,include_old=True) if not m[3]])
        _ADMIN_STATE[uid]={'mode':'bcast_wait','group':g}
        return (f'📣 اكتبي الرسالة لـ «{GROUPS[g]}» ({n} عميل).\n(ممكن تبعتي صورة أو ملف كمان)\nهيظهرلك تأكيد قبل الإرسال.',
                [[{'text':'❌ إلغاء','callback_data':'adm:cancel'}]])
    if a=='bsend':return admin_broadcast(uid),admin_menu()
    if a=='month':
        tid=int(p[2]);w,_=_who(tid)
        return _confirm(f'📅 تفعيل/تجديد الاشتراك الشهري لـ {w}؟\n(لو ساري هيتمد شهر من نهايته)',f'adm:monthok:{tid}',f'adm:c:{tid}')
    if a=='monthok':return admin_do_month(uid,int(p[2])),[[{'text':'👤 بطاقة العميل','callback_data':f'adm:c:{p[2]}'},{'text':'🏠 القائمة','callback_data':'adm:menu'}]]
    if a=='week':
        tid=int(p[2]);w,_=_who(tid)
        return _confirm(f'🗓️ تمديد اشتراك {w} أسبوع؟\n(لو ساري هيتمد أسبوع من نهايته)',f'adm:weekok:{tid}',f'adm:c:{tid}')
    if a=='weekok':return admin_do_week(uid,int(p[2])),[[{'text':'👤 بطاقة العميل','callback_data':f'adm:c:{p[2]}'},{'text':'🏠 القائمة','callback_data':'adm:menu'}]]
    if a=='addq':
        tid,n=int(p[2]),int(p[3]);w,_=_who(tid)
        return _confirm(f'➕ إضافة {_days(n)} لرصيد {w}؟',f'adm:addok:{tid}:{n}',f'adm:c:{tid}')
    if a=='addok':return admin_do_add(uid,int(p[2]),int(p[3])),[[{'text':'👤 بطاقة العميل','callback_data':f'adm:c:{p[2]}'},{'text':'🏠 القائمة','callback_data':'adm:menu'}]]
    if a=='stop':
        tid=int(p[2]);w,_=_who(tid)
        return _confirm(f'⛔ إيقاف اشتراك {w}؟ (الرصيد والشهري والتجربة)',f'adm:stopok:{tid}',f'adm:c:{tid}')
    if a=='stopok':return admin_do_stop(uid,int(p[2])),[[{'text':'👤 بطاقة العميل','callback_data':f'adm:c:{p[2]}'},{'text':'🏠 القائمة','callback_data':'adm:menu'}]]
    if a=='del':
        tid=int(p[2]);w,_=_who(tid)
        return (f'⚠️ هتحذفي العميل {w} (ID: {tid}) بالكامل: رصيده، وتجربته، ورقمه، وطلباته.\nمتأكدة؟',
                [[{'text':'🗑️ تأكيد الحذف','callback_data':f'reset:{tid}'},{'text':'❌ إلغاء','callback_data':f'adm:c:{tid}'}]])
    return 'اختاري من القائمة.',admin_menu()


ONLINE_MIN=int(os.getenv('ONLINE_MINUTES','5'))
_seen_cache={}
def touch_seen(tid,action=''):
    """يسجّل آخر نشاط للعميل (مرة كل 30 ثانية بالكتير علشان ما نتقلش على القاعدة)."""
    if not tid or tid in ADMINS:return
    now=time.time()
    if now-_seen_cache.get(tid,0)<30:return
    _seen_cache[tid]=now
    try:
        with Session.begin() as db:
            r=db.get(LastSeen,tid)
            if r:r.seen_at=utcnow();r.action=(action or '')[:64]
            else:db.add(LastSeen(telegram_id=tid,seen_at=utcnow(),action=(action or '')[:64]))
    except Exception:LOG.exception('touch_seen')

def _online_rows(minutes):
    since=utcnow()-timedelta(minutes=minutes)
    with Session() as db:
        out=[]
        old=_old_trials(db)
        for r in db.scalars(select(LastSeen).where(LastSeen.seen_at>=since).order_by(LastSeen.seen_at.desc())).all():
            if r.telegram_id in old:continue
            c=db.get(Customer,r.telegram_id);info=db.get(CustomerInfo,r.telegram_id);cr=db.get(Credit,r.telegram_id)
            ok=eligible(db,r.telegram_id);mode=cr.mode if cr else 'none'
            state=('مشترك' if mode=='paid' and ok else 'تجربة' if mode=='trial' and ok else
                   'اشتراكه خلص' if mode=='paid' else 'تجربته خلصت' if mode=='trial' else 'جديد')
            seen=r.seen_at if r.seen_at.tzinfo else r.seen_at.replace(tzinfo=timezone.utc)
            out.append(dict(tid=r.telegram_id,user=('@'+c.username) if c and c.username else '',
                            name=' '.join(x for x in ((info.first_name if info else '') or '',(info.last_name if info else '') or '') if x),
                            state=state,ago=int((utcnow()-seen).total_seconds()//60),action=r.action or ''))
    return out

def online_text():
    now=_online_rows(ONLINE_MIN);m15=_online_rows(15);h1=_online_rows(60);d1=_online_rows(1440)
    by={}
    for r in now:by[r['state']]=by.get(r['state'],0)+1
    lines=[f'🟢 العملاء الأونلاين دلوقتي (آخر {ONLINE_MIN} دقايق): {len(now)}']
    if by:lines.append('  '+' | '.join(f'{k}: {v}' for k,v in sorted(by.items(),key=lambda x:-x[1])))
    lines+=[f'آخر 15 دقيقة: {len(m15)}',f'آخر ساعة: {len(h1)}',f'آخر 24 ساعة: {len(d1)}',
            '','ملحوظة: تيليجرام مش بيقول للبوت مين فاتح التطبيق، فالأونلاين هنا = اللي كتب أو داس زرار في البوت في الوقت ده.']
    kb=[[{'text':'👥 تفاصيلهم','callback_data':'adm:online:d'},{'text':'🔄 تحديث','callback_data':'adm:online'}],
        [{'text':'🕐 تفاصيل آخر ساعة','callback_data':'adm:online:h'}],
        [{'text':'🏠 القائمة','callback_data':'adm:menu'}]]
    return '\n'.join(lines),kb

def online_details(minutes):
    rows=_online_rows(minutes)
    if not rows:return f'مفيش عملاء نشطين في آخر {minutes} دقيقة.',None
    head=f'👥 النشطين في آخر {minutes} دقيقة ({len(rows)}):'
    lines=[f"{i}. {r['user'] or r['name'] or r['tid']} — {r['state']} — من {r['ago']} د"+(f" — {r['action']}" if r['action'] else '')
           for i,r in enumerate(rows[:60],1)]
    kb=[[{'text':f"🔎 {(r['user'] or r['name'] or str(r['tid']))[:24]}",'callback_data':f"adm:c:{r['tid']}"}] for r in rows[:20]]
    kb.append([{'text':'⬅️ رجوع','callback_data':'adm:online'}])
    more=f'\n… و{len(rows)-60} كمان' if len(rows)>60 else ''
    return head+'\n'+'\n'.join(lines)+more,kb

def process(update):
    msg=update.get('message')
    cb=update.get('callback_query')
    # العميل اللي تجربته أو اشتراكه خلص: كل حاجة بترد بزرار خدمة العملاء بس
    who_id=(cb or {}).get('from',{}).get('id') or ((msg or {}).get('from') or {}).get('id')
    save_profile((cb or {}).get('from') or ((msg or {}).get('from') if msg and msg.get('chat',{}).get('type')=='private' else None))
    if who_id and (cb or (msg and msg['chat']['type']=='private')):
        ensure_user(who_id,((cb or msg).get('from') or {}).get('username',''))
        touch_seen(who_id,(cb or {}).get('data') or ((msg or {}).get('text') or '')[:40])
        if start_trial_now(who_id):                         # أول دخول: التجربة بتتفعّل لوحدها
            welcome_new(who_id)
            if msg and ((msg.get('text') or '').strip().split('@')[0].lower() in ('/start','')):
                return
        state=expired_state(who_id)
        if state:
            if cb:_ack({'callback_query_id':cb['id']})
            data=(cb or {}).get('data','')
            text=((msg or {}).get('text') or '').strip()
            if msg and msg.get('contact'):
                on_contact(msg)
            elif data=='expert' or text.split('@')[0].lower()=='/expert':
                expert_request(who_id)
            elif text and not text.startswith('/') and handle_wa_text(who_id,text):
                pass
            elif data=='contact' or text.split('@')[0].lower()=='/contact':
                contact(who_id)
            elif data=='buy' or text.split('@')[0].lower()=='/subscribe' and WHOP_API_KEY:
                send_buy(who_id)
            elif data=='request:monthly':
                r=subscribe_now(who_id,monthly=True)
                if r:send(who_id,r,None)
            elif data=='request:subscription' and not WHOP_CHECKOUT_URL:
                r=subscribe_now(who_id)
                if r:send(who_id,r,None)
            elif text and not text.startswith('/'):
                if can_contact(who_id):
                    w,_=_who(who_id)
                    _notify_admins(f'✉️ رسالة من عميل (اشتراكه منتهي)\nالعميل: {w}\nالـ ID: {who_id}\n\n{text[:1500]}\n\nللرد: /r {who_id} الرسالة',tid=who_id)
                    send(who_id,ended_short(state)+'\nاضغط «اشترك الآن» لإتمام الاشتراك.',expired_kb())
                else:support_only_paid(who_id,quiet=True)
            else:
                send(who_id,ended_short(state),expired_kb())
            return
    if cb and cb.get('data')=='buy':
        _ack({'callback_query_id':cb['id']})
        send_buy(cb['from']['id']);return
    if cb and cb.get('data') in ('pre','contact','expert'):
        uid=cb['from']['id'];ensure_user(uid,cb['from'].get('username',''))
        _ack({'callback_query_id':cb['id']})
        {'pre':send_premarket,'contact':contact,'expert':expert_request}[cb['data']](uid)
        return
    if cb and cb['from']['id'] in ADMINS and (cb.get('data') or '').startswith('adm:'):
        uid=cb['from']['id']
        _ack({'callback_query_id':cb['id']})
        r=admin_callback(uid,cb['data'])
        if r is None:return
        if isinstance(r,tuple):send(uid,r[0],r[1])
        else:send(uid,r,admin_menu())
        return
    if cb:
        uid=cb['from']['id'];username=cb['from'].get('username','')
        response=interact(uid,username,cb.get('data',''))
        kb=MAIN_MENU
        if response is None:                    # البوت بعت رسالته بنفسه (زي طلب رقم الموبايل)
            _ack({'callback_query_id':cb['id']});return
        if isinstance(response,tuple):response,kb=response
        _ack({'callback_query_id':cb['id'],'text':LOC.text(uid,response)[:190] if UI_LANG_AUTO else response[:190],'show_alert':False})
        send(uid,response,kb)
        return
    if msg and msg['chat']['type']=='private':
        uid=msg['from']['id'];ensure_user(uid,msg['from'].get('username',''))
        if uid in ADMINS and admin_input(uid,msg):return
        if msg.get('contact'):
            on_contact(msg);return
        text=(msg.get('text') or '').strip()
        cmd=text.split()[0].split('@')[0].lower() if text.startswith('/') else ''
        if uid in ADMINS and cmd in ('/admin','/start','/menu'):
            show_admin_menu(uid);return
        # أوامر القائمة
        if cmd=='/subscribe' and WHOP_API_KEY:
            send_buy(uid);return
        if cmd=='/subscribe' and WHOP_CHECKOUT_URL:
            send(uid,'💳 اضغط الزر التالي لإتمام الاشتراك والدفع بأمان عبر Whop.',subscribe_kb());return
        if cmd in ('/trial','/subscribe','/mine','/today','/account'):
            r={'/trial':lambda:'تجربتك المجانية مفعّلة تلقائيًا ✅','/subscribe':lambda:subscribe_now(uid),
               '/mine':lambda:mine(uid),'/today':lambda:mine_today(uid),'/account':lambda:account(uid)}[cmd]()
            if r is not None:send(uid,r,MAIN_MENU)
            return
        if cmd=='/premarket':send_premarket(uid);return
        if cmd=='/contact':contact(uid);return
        if cmd=='/expert':expert_request(uid);return
        # الإدارة: /sub <رقم الطلب> <عدد الأيام> ← تفعيل اشتراك بعدد أيام مخصص
        if uid in ADMINS and text.startswith('/sub'):
            p=text.split()
            if len(p)!=3 or not p[1].isdigit() or not p[2].isdigit() or int(p[2])<1:
                send(uid,'الصيغة: /sub <رقم الطلب> <عدد التوصيات>\nمثال: /sub 12 40');return
            send(uid,decide(uid,'approve',int(p[1]),int(p[2])) );return
        # الإدارة: /month <ID> [عدد الشهور] ← تفعيل أو تجديد الاشتراك الشهري (من دلوقتي، أو من نهاية الحالي لو ساري)
        if uid in ADMINS and cmd=='/month':
            p=text.split()
            if len(p) not in (2,3) or not p[1].isdigit() or (len(p)==3 and not p[2].isdigit()):
                send(uid,'الصيغة: /month <ID العميل> [عدد الشهور]\nمثال: /month 123456789 ← شهر واحد\nمثال: /month 123456789 3 ← ٣ شهور');return
            tid,n=int(p[1]),int(p[2]) if len(p)==3 else 1
            with Session.begin() as db:
                c=db.get(Customer,tid)
                if not c:send(uid,'هذا العميل غير موجود في البوت.');return
                until=grant_month(db,tid,f'admin_month:{utcnow().isoformat()}',n,kind='month_admin')
                c.status='active'
            set_expired_commands(tid,False)
            try:send(tid,f'✅ تم تفعيل اشتراكك الشهري في الصفوة حتى {_fmt_date(until)}.\nستصلك التوصيات الجديدة هنا فور صدورها 👑',MAIN_MENU)
            except Exception:pass
            send(uid,f'✅ الاشتراك الشهري للعميل {tid} ساري حتى {_fmt_date(until)}.');return
        # الإدارة: /halted <السهم> <آخر سعر> [اليوم] ← التوصية اتقفلت غلط والسهم متوقف: ترجع مفتوحة،
        # والعملاء ياخدوا تصحيح بأداءها لحد دلوقتي، والإغلاق بعد عودة التداول بقرار الإدارة
        # الإدارة: /trialoffer [أيام] ← عرض الاشتراك للي تجربتهم خلصت آخر N يوم (افتراضي ٢) ولسه ما اشتركوش
        # الإدارة: /weekoffer [أيام] ← عرض تمديد أسبوع للي تجربتهم خلصت ولسه ما اشتركوش (من غير رقم = الكل)
        if uid in ADMINS and cmd=='/weekoffer':
            if not WHOP_WEEK_PLAN_ID:
                send(uid,'لازم الأول تحطي WHOP_WEEK_CHECKOUT_URL (لينك خطة الأسبوع على Whop) في إعدادات Bot و API.');return
            p=text.split()
            try:days=float(p[1]) if len(p)>1 else None
            except ValueError:send(uid,'الصيغة: /weekoffer [عدد الأيام]\nمثال: /weekoffer أو /weekoffer 3');return
            since=utcnow()-timedelta(days=days) if days else None
            with Session() as db:
                tids=[]
                for c in db.scalars(select(Customer).where(Customer.status=='expired')).all():
                    tid=c.telegram_id
                    cr=db.get(Credit,tid)
                    if not cr or cr.mode!='trial' or cr.trial_wins<TRIAL_WINS or _paid_before(db,tid) or eligible(db,tid):continue
                    if since:
                        last=db.scalar(select(CreditLedger.created_at).where(CreditLedger.telegram_id==tid,CreditLedger.kind=='trial_win')
                                       .order_by(CreditLedger.created_at.desc()).limit(1))
                        if last is None:continue
                        if last.tzinfo is None:last=last.replace(tzinfo=timezone.utc)
                        if last<since:continue
                    tids.append(tid)
            send(uid,f'⏳ بيبعت عرض الأسبوع لـ {len(tids)} عميل...')
            sent=[]
            for tid in tids:
                if send_week_offer(tid):sent.append(tid)
                time.sleep(0.05)
            send(uid,f'📨 عرض تمديد الأسبوع ({WEEK_PRICE}$) اتبعت لـ {len(sent)} عميل'
                 +(f' (و{len(tids)-len(sent)} كان اتبعتلهم قبل كده أو الإرسال فشل)' if len(tids)>len(sent) else '')
                 +('\n'+', '.join(str(t) for t in sent) if sent else ''));return
        # الإدارة: /trialreopen [حد العائد] [preview] ← يفتح تجربة إضافية للي تجربتهم خلصت وإجمالي عائدهم أقل من الحد (افتراضي TRIAL_MIN_RETURN)
        # الإدارة: /trialday [YYYY-MM-DD] ← تقرير عملاء التجربة ليوم (افتراضي النهارده)
        # الإدارة: /newtrials [YYYY-MM-DD] ← عدد التجارب الجديدة النهارده لحد دلوقتي (بتوقيت القاهرة)
        if uid in ADMINS and cmd=='/online':
            t,kb=online_text();send(uid,t,kb);return
        if uid in ADMINS and cmd=='/newtrials':
            p=text.split()
            d=p[1] if len(p)>1 and re.fullmatch(r'\d{4}-\d{2}-\d{2}',p[1]) else None
            send(uid,new_trials_text(d));return
        if uid in ADMINS and cmd=='/countries':
            countries_report(uid);return
        if uid in ADMINS and cmd=='/trialresults':
            p=text.split()[1:]
            days=int(p[0]) if p and p[0].isdigit() else None
            n=len(trial_results_targets(days))
            if not n:send(uid,'مفيش عملاء محتاجين رسالة النتيجة'+(f' (اللي تجربتهم خلصت في آخر {days} يوم).' if days else '.'));return
            send(uid,f'📨 رسالة نتيجة التجربة + زرار التمديد هتتبعت لـ {n} عميل'
                     +(f' (تجربتهم خلصت في آخر {days} يوم)' if days else ' (كل اللي تجربتهم خلصت وما اشتروش)')
                     +'.\nكل عميل بياخدها مرة واحدة بس. أكمّل؟',
                 [[{'text':'✅ ابعت','callback_data':f'adm:trres:{days or 0}'},{'text':'❌ إلغاء','callback_data':'adm:cancel'}]])
            return
        if uid in ADMINS and cmd in ('/gift2027','/gift'):
            tg=gift_targets()
            if not tg:send(uid,'كل العملاء خدوا الهدية قبل كده.');return
            from collections import Counter
            c=Counter(tg.values())
            send(uid,f'🎁 هدية السنة الجديدة: أسبوع مجاني لـ {len(tg)} عميل\n'
                     f'💳 مشتركين: {c["paid"]} (الأسبوع بيتضاف على اشتراكهم)\n'
                     f'🎁 في التجربة: {c["trial"]} (الأسبوع بيتضاف على آخر تجربتهم)\n'
                     f'⛔ منتهي: {c["expired"]} (تجربة أسبوع من أول توصيات قبل الافتتاح)\n'
                     f'🚫 حاظرين البوت ومش هتوصلهم: {gift_targets.blocked}\n'
                     f'(نفس عملاء قائمة «اختاري المجموعة» = {len(tg)+gift_targets.blocked} من غير «🆕 جديد»)\n'
                     'كل عميل بياخدها مرة واحدة بس. أكمّل؟',
                 [[{'text':'✅ ابعت','callback_data':'adm:gift:go'},{'text':'❌ إلغاء','callback_data':'adm:cancel'}]])
            return
        if uid in ADMINS and cmd=='/syncprofile':
            import threading
            send(uid,'⏳ بيحدّث وصف البوت وأوامره... هيوصلك تقرير لما يخلص.')
            threading.Thread(target=sync_bot_profile,args=(uid,),daemon=True).start();return
        if uid in ADMINS and cmd in ('/day','/summary'):
            p=text.split()
            d=p[1] if len(p)>1 and re.fullmatch(r'\d{4}-\d{2}-\d{2}',p[1]) else None
            t,kb=day_summary(d);send(uid,t,kb);return
        if uid in ADMINS and cmd in ('/volatility','/vol'):
            p=text.split()[1:]
            lv=next((x for x in p if x in VOL_LEVELS),None)
            d=next((x for x in p if re.fullmatch(r'\d{4}-\d{2}-\d{2}',x)),None)
            send(uid,'⏳ بيجهّز التقرير...');volatility_report(uid,lv,d);return
        if uid in ADMINS and cmd=='/trialday':
            p=text.split()
            d=p[1] if len(p)>1 and re.fullmatch(r'\d{4}-\d{2}-\d{2}',p[1]) else None
            send(uid,'⏳ بيجهّز التقرير...');trial_day_report(uid,d);return
        if uid in ADMINS and cmd=='/trialreopen':
            p=text.split()[1:]
            preview=any(x.lower() in ('preview','معاينة') for x in p)
            nums=[x for x in p if re.fullmatch(r'-?\d+(\.\d+)?',x)]
            lim=float(nums[0]) if nums else (TRIAL_MIN_RETURN or 30)
            from common import _ledger
            picked=[]
            with Session() as db:
                cache={}
                for c in db.scalars(select(Customer).where(Customer.status=='expired')).all():
                    tid=c.telegram_id;cr=db.get(Credit,tid)
                    if not cr or cr.mode!='trial' or _paid_before(db,tid) or eligible(db,tid):continue
                    if db.scalar(select(CreditLedger.id).where(CreditLedger.telegram_id==tid,CreditLedger.kind=='trial_reopen')):continue
                    _,_,rets=_sig_totals(customer_signals(db,tid,cache))
                    if not rets:continue
                    r=sum(rets)
                    if r<lim:picked.append((tid,r))
            if preview or not picked:
                from collections import Counter
                b=Counter('أقل من -20%' if r<-20 else 'من -20% لـ0' if r<0 else 'من 0 لـ15%' if r<15 else f'من 15% لـ{lim:g}%' for _,r in picked)
                send(uid,f'👀 معاينة: {len(picked)} عميل تجربتهم خلصت وإجمالي عائدهم أقل من {lim:g}%\n'
                     +'\n'.join(f'{k}: {v}' for k,v in b.items())
                     +('\n\nللإرسال: /trialreopen '+f'{lim:g}' if picked and preview else ''));return
            send(uid,f'⏳ بيفتح تجربة إضافية لـ {len(picked)} عميل...')
            done=[]
            for tid,r in picked:
                with Session.begin() as db:
                    if not _ledger(db,tid,'trial_reopen','trial_reopen',0):continue
                    if TRIAL_LEN_DAYS>0:set_trial_window(db,tid,TRIAL_REOPEN_DAYS)
                    else:
                        h=db.get(TrialHold,tid)
                        if h:h.hold=True;h.trial_ret=round(r,2);h.updated_at=utcnow()
                        else:db.add(TrialHold(telegram_id=tid,hold=True,trial_ret=round(r,2),updated_at=utcnow()))
                    c=db.get(Customer,tid)
                    if c:c.status='active'
                try:set_expired_commands(tid,False)
                except Exception:pass
                try:
                    if TRIAL_LEN_DAYS>0:
                        with Session() as db:tu=trial_window_until(db,tid)
                        send(tid,TRIAL_REOPEN_TEXT_DAYS.format(d=_fmt_date(tu)),MAIN_MENU)
                    else:send(tid,TRIAL_REOPEN_TEXT.format(n=f'{TRIAL_MIN_RETURN or lim:g}'),MAIN_MENU)
                    done.append(tid)
                except Exception:LOG.warning('trial reopen msg to %s failed',tid)
                time.sleep(0.05)
            send(uid,f'🎁 اتفتحت تجربة إضافية لـ {len(picked)} عميل، والرسالة وصلت لـ {len(done)}.');return
        if uid in ADMINS and cmd=='/trialoffer':
            p=text.split()
            try:days=float(p[1]) if len(p)>1 else 2
            except ValueError:send(uid,'الصيغة: /trialoffer [عدد الأيام]\nمثال: /trialoffer 2');return
            since=utcnow()-timedelta(days=days)
            with Session() as db:
                tids=[]
                for c in db.scalars(select(Customer).where(Customer.status=='expired')).all():
                    tid=c.telegram_id
                    cr=db.get(Credit,tid)
                    if not cr or cr.mode!='trial' or cr.trial_wins<TRIAL_WINS or _paid_before(db,tid) or eligible(db,tid):continue
                    last=db.scalar(select(CreditLedger.created_at).where(CreditLedger.telegram_id==tid,CreditLedger.kind=='trial_win')
                                   .order_by(CreditLedger.created_at.desc()).limit(1))
                    if last is None:continue
                    if last.tzinfo is None:last=last.replace(tzinfo=timezone.utc)
                    if last>=since:tids.append(tid)
            sent=[tid for tid in tids if send_trial_offer(tid)]
            send(uid,f'📨 عرض الاشتراك اتبعت لـ {len(sent)} عميل تجربتهم خلصت آخر {days:g} يوم'
                 +(f' (و{len(tids)-len(sent)} كان اتبعتلهم قبل كده أو الإرسال فشل)' if len(tids)>len(sent) else '')
                 +('\n'+', '.join(str(t) for t in sent) if sent else ''));return
        if uid in ADMINS and cmd=='/halted':
            p=text.split()
            usage=('الصيغة: /halted <السهم> <آخر سعر تداول> [اليوم]\n'
                   'مثال: /halted CNEY 4.02 2026-12-18\n'
                   'وبعدها على خدمة safwa-scanner: REOPEN_HALTED=CNEY@2026-12-18')
            try:
                sym=p[1].upper();price=float(p[2]);day=p[3] if len(p)>3 else None
                if day:datetime.strptime(day,'%Y-%m-%d')
            except Exception:
                send(uid,usage);return
            with Session.begin() as db:
                q=select(Event).where(Event.symbol==sym,Event.kind=='open')
                if day:q=q.where(Event.signal_id.like(f'{day}:%'))
                opened=db.scalars(q.order_by(Event.id.desc())).first()
                if not opened:send(uid,f'مش لاقي توصية لـ {sym}'+(f' يوم {day}' if day else '')+'.');return
                sid=opened.signal_id
                try:entry=float(_entry_price(opened.payload))
                except Exception:send(uid,'مش لاقي سعر الشراء في التوصية.');return
                pct=(price/entry-1)*100
                closing=db.scalars(select(Event).where(Event.signal_id==sid,Event.kind.in_(('eod','eod_rest')))).all()
                for ev in closing:                    # نشيل الإغلاق الغلط، علشان الإغلاق الحقيقي يتسجل لما التداول يرجع
                    for d in db.scalars(select(Delivery).where(Delivery.event_id==ev.id)).all():db.delete(d)
                    db.delete(ev)
                body=(f'{sym}\n📝 تصحيح: الصفقة لا تزال مفتوحة\n'
                      f'⏸️ تداول السهم متوقف حاليًا — آخر سعر تداول {price:g} ({pct:+.2f}%)\n'
                      'ستُحسب نتيجة الصفقة بعد عودة التداول')
                ids=sorted(set(db.scalars(select(Delivery.telegram_id).where(Delivery.event_id==opened.id,Delivery.status=='sent')).all()))
                note=Event(event_key=f'{sid}:halted:{utcnow().isoformat()}',signal_id=sid,symbol=sym,kind='notice',payload=body)
                db.add(note);db.flush()
                for tid in ids:db.add(Delivery(event_id=note.id,telegram_id=tid))
            send(uid,f'✅ توصية {sym} ({sid}) رجعت مفتوحة، وأداءها لحد دلوقتي {pct:+.2f}%. رسالة التصحيح هتتبعت لـ {len(ids)} عميل.\n'
                     f'⚠️ علشان الماسح يتابعها ويبلّغك لما التداول يرجع: حطي على خدمة safwa-scanner المتغير '
                     f'REOPEN_HALTED={sym}@{sid[:10]}');return
        # الإدارة: /fix <السهم> <السعر> [اليوم] ← تصحيح سعر إغلاق آخر اليوم (مثلًا سهم كان متوقف والإغلاق اتحسب على سعر قديم)
        if uid in ADMINS and cmd=='/fix':
            import re as _re
            p=text.split()
            usage=('الصيغة: /fix <السهم> <السعر الصح> [اليوم]\n'
                   'مثال: /fix CNEY 4.02 2026-12-18\n'
                   'بيعدّل نتيجة إغلاق التوصية في البوت، وبيبعت للعملاء اللي استلموها رسالة تصحيح بلغتهم.')
            try:
                sym=p[1].upper();price=float(p[2]);day=p[3] if len(p)>3 else None
                if day:datetime.strptime(day,'%Y-%m-%d')
            except Exception:
                send(uid,usage);return
            with Session.begin() as db:
                q=select(Event).where(Event.symbol==sym,Event.kind=='open')
                if day:q=q.where(Event.signal_id.like(f'{day}:%'))
                opened=db.scalars(q.order_by(Event.id.desc())).first()
                if not opened:send(uid,f'مش لاقي توصية لـ {sym}'+(f' يوم {day}' if day else '')+'.');return
                sid=opened.signal_id
                closing=db.scalars(select(Event).where(Event.signal_id==sid,Event.kind.in_(('eod','eod_rest')))
                                   .order_by(Event.id.desc())).first()
                if not closing:send(uid,f'توصية {sym} ({sid}) ما اتقفلتش آخر اليوم، فمفيش إغلاق أصححه.');return
                try:entry=float(_entry_price(opened.payload))
                except Exception:send(uid,'مش لاقي سعر الشراء في التوصية.');return
                pct=(price/entry-1)*100
                if closing.kind=='eod':
                    body=f'{sym}\n📝 تصحيح النتيجة — تم احتساب إغلاق الصفقة على سعر {price:g} ({pct:+.2f}%)\n(بدلًا من الرقم السابق الخاطئ)'
                else:
                    m=_re.search(r'\(النتيجة المحتسبة: [^)]*\)',closing.payload or '')
                    body=(f'{sym}\n📝 تصحيح النتيجة — تم احتساب إغلاق الكمية المتبقية على سعر {price:g} ({pct:+.2f}%)\n'
                          '(بدلًا من الرقم السابق الخاطئ)'+(f'\n{m.group(0)}' if m else ''))
                old=closing.payload;closing.payload=body
                ids=sorted(set(db.scalars(select(Delivery.telegram_id).where(Delivery.event_id==opened.id,Delivery.status=='sent')).all()))
                note=Event(event_key=f'{sid}:fix:{utcnow().isoformat()}',signal_id=sid,symbol=sym,kind='notice',payload=body)
                db.add(note);db.flush()
                for tid in ids:db.add(Delivery(event_id=note.id,telegram_id=tid))
            LOG.info('fix %s: %r -> %r',sid,old,body)
            send(uid,f'✅ اتصحح إغلاق {sym} ({sid}) على {price:g} ({pct:+.2f}%)، وهتتبعت رسالة التصحيح لـ {len(ids)} عميل.\n'
                     'ملحوظة: رسالة القناة وحصاد اليوم اللي اتبعتوا مش بيتعدلوا.');return
        # الإدارة: /period <ID> [من] <لحد> ← اشتراك لفترة محددة بالتاريخ (بتوقيت نيويورك)
        if uid in ADMINS and cmd=='/period':
            p=text.split()
            usage=('الصيغة: /period <ID العميل> <من> <لحد>\n'
                   'مثال: /period 123456789 2026-12-20 2027-01-20\n'
                   'أو من النهارده: /period 123456789 2027-01-20')
            try:
                tid=int(p[1])
                d1=datetime.strptime(p[2],'%Y-%m-%d') if len(p)==4 else None
                d2=datetime.strptime(p[-1],'%Y-%m-%d')
                if len(p) not in (3,4):raise ValueError
            except Exception:
                send(uid,usage);return
            start=d1.replace(tzinfo=NY).astimezone(timezone.utc) if d1 else utcnow()
            until=(d2.replace(tzinfo=NY)+timedelta(days=1)-timedelta(minutes=1)).astimezone(timezone.utc)
            if until<=start or until<=utcnow():
                send(uid,'تاريخ النهاية لازم يكون بعد تاريخ البداية وبعد النهارده.\n'+usage);return
            with Session.begin() as db:
                c=db.get(Customer,tid)
                if not c:send(uid,'هذا العميل غير موجود في البوت.');return
                grant_period(db,tid,start,until,f'admin_period:{utcnow().isoformat()}')
            future=start>utcnow()
            if not future:set_expired_commands(tid,False)
            try:
                if future:
                    send(tid,f'✅ تم تسجيل اشتراكك في الصفوة من {_fmt_date(start)} حتى {_fmt_date(until)}.\n'
                             f'ستصلك التوصيات الجديدة هنا بداية من {_fmt_date(start)} 👑',MAIN_MENU)
                else:
                    send(tid,f'✅ تم تفعيل اشتراكك الشهري في الصفوة حتى {_fmt_date(until)}.\nستصلك التوصيات الجديدة هنا فور صدورها 👑',MAIN_MENU)
            except Exception:pass
            send(uid,f'✅ اشتراك العميل {tid} من {_fmt_date(start)} حتى {_fmt_date(until)}'
                     +(' (هيبدأ في معاده).' if future else '.'));return
        # الإدارة: /add <ID> <عدد> ← إضافة توصيات للرصيد ، /set <ID> <عدد> ← تحديد الرصيد (0 = إيقاف)
        if uid in ADMINS and (text.startswith('/add') or text.startswith('/set')):
            p=text.split()
            if len(p)!=3 or not p[1].isdigit() or not p[2].isdigit():
                send(uid,'الصيغة:\n/add <ID العميل> <عدد التوصيات> ← إضافة للرصيد\n/set <ID العميل> <عدد التوصيات> ← تحديد الرصيد (0 = إيقاف)');return
            tid,n=int(p[1]),int(p[2])
            with Session.begin() as db:
                c=db.get(Customer,tid)
                if not c:send(uid,'هذا العميل غير موجود في البوت.');return
                cr=credit(db,tid)
                if text.startswith('/add'):
                    bal=add_credits(db,tid,n,f'admin:{utcnow().isoformat()}',kind='admin')
                else:
                    cr.balance=n;cr.mode='paid' if n else cr.mode
                    if not n and cr.mode=='trial':cr.trial_wins=TRIAL_WINS;release_trial_hold(db,tid)
                    if not n:stop_month(db,tid)                  # إيقاف = الرصيد والاشتراك الشهري
                    db.add(credit(db,tid));bal=n
                ok=eligible(db,tid)
                c.status='active' if ok else 'expired'
            set_expired_commands(tid,not ok)
            if ok:
                try:send(tid,f'✅ رصيدك في الصفوة الآن: {_days(bal)}.',MAIN_MENU)
                except Exception:pass
            send(uid,f'✅ رصيد العميل {tid} الآن: {_days(bal)}.' if ok else f'⛔ تم إيقاف اشتراك العميل {tid}.')
            return
        # الإدارة: /purge_replay ← حذف أحداث الإعادة/الاختبار القديمة اللي دخلت قاعدة البيانات بالغلط
        if uid in ADMINS and cmd=='/purge_replay':
            from sqlalchemy import delete
            from common import is_replay
            with Session.begin() as db:
                bad=[e for e in db.scalars(select(Event)).all() if is_replay(e.payload)]
                sids={e.signal_id for e in bad}
                ids=[e.id for e in db.scalars(select(Event).where(Event.signal_id.in_(sids))).all()] if sids else []
                if ids:
                    db.execute(delete(Delivery).where(Delivery.event_id.in_(ids)))
                    db.execute(delete(Event).where(Event.id.in_(ids)))
                if sids:db.execute(delete(HistoricalDelivery).where(HistoricalDelivery.signal_id.in_(sids)))
            send(uid,f'🧹 اتحذفت {len(sids)} توصية من الإعادات القديمة ({len(ids)} رسالة).');return
        # الإدارة: /queue ← حالة رسايل آخر توصيتين (اتبعتت ولا لأ ولمين)
        if uid in ADMINS and cmd=='/queue':
            with Session() as db:
                evs=list(db.scalars(select(Event).order_by(Event.id.desc()).limit(6)).all())
                lines=['📬 آخر الرسايل:']
                for ev in evs:
                    ds=list(db.scalars(select(Delivery).where(Delivery.event_id==ev.id)).all())
                    st={}
                    for d in ds:st[d.status]=st.get(d.status,0)+1
                    lines.append(f'\n{ev.symbol} — {ev.kind}: '+(', '.join(f'{k} {v}' for k,v in st.items()) or 'لا أحد'))
                    for d in ds:
                        if d.status!='sent':lines.append(f'  {d.telegram_id}: {d.status} {(d.error or "")[:120]}')
            send(uid,'\n'.join(lines)[:4000]);return
        # الإدارة: /who <ID> ← بيانات العميل
        if uid in ADMINS and cmd=='/who':
            p=text.split()
            if len(p)!=2 or not p[1].isdigit():
                send(uid,'الصيغة: /who <ID العميل>');return
            t=int(p[1]);_fill_from_getchat(t);d=info(t)
            lines=[f'👤 العميل {t}',f'الاسم: {d["name"] or "—"}',f'اسم المستخدم: {"@"+d["username"] if d["username"] else "—"}',
                   f'لغة التطبيق: {LANG_AR.get((d["lang"] or "").split("-")[0],d["lang"] or "—")}',
                   f'بريميوم: {"نعم" if d["premium"] else "لا"}',f'الرقم: {"+"+d["phone"] if d["phone"] else "لم يشاركه"}',
                   f'واتساب (طلب خبير): {"+"+d["whatsapp"] if d.get("whatsapp") else "—"}',
                   f'النبذة: {d["bio"] or "—"}']
            body='\n'.join(lines)
            ents=None
            if d['name']:
                i=body.find(d['name'])
                ents=[{'type':'text_mention','offset':_utf16(body[:i]),'length':_utf16(d['name']),'user':{'id':t}}]
            wa=d.get('whatsapp') or d['phone']
            kb=[[{'text':'💬 واتساب','url':f'https://wa.me/{wa}'}]] if wa else None
            try:send(uid,body,kb,ents)
            except Exception:send(uid,body,kb)
            return
        # الإدارة: /reset <ID> ← حذف العميل بالكامل (بعد تأكيد)
        if uid in ADMINS and cmd=='/reset':
            p=text.split()
            if len(p)!=2 or not p[1].isdigit():
                send(uid,'الصيغة: /reset <ID العميل>');return
            w,_=_who(int(p[1]))
            send(uid,f'⚠️ هتحذف العميل {w} (ID: {p[1]}) بالكامل: رصيده، وتجربته، ورقمه، وطلباته.\nمتأكدة؟',
                 [[{'text':'🗑️ تأكيد الحذف','callback_data':f'reset:{p[1]}'},{'text':'❌ إلغاء','callback_data':'noop'}]])
            return
        # الإدارة: /customers ← قايمة كل العملا (رسالة + ملف CSV)
        if uid in ADMINS and cmd=='/customers':
            send_customers(uid);return
        if text=='/myid':
            send(uid,f'رقم حسابك (ID): {uid}');return
        # الإدارة: /r <ID> <الرسالة> ← رد على عميل من البوت
        if uid in ADMINS and text.startswith('/r '):
            parts=text.split(' ',2)
            if len(parts)<3 or not parts[1].isdigit():
                send(uid,'الصيغة: /r <ID العميل> <الرسالة>');return
            try:send(int(parts[1]),f'📩 رسالة من فريق الصفوة:\n{parts[2]}');send(uid,'✅ تم الإرسال')
            except Exception as exc:send(uid,f'لم يتم الإرسال: {str(exc)[:150]}')
            return
        # رقم واتساب بعد طلب متابعة مع خبير
        if text and not text.startswith('/') and handle_wa_text(uid,text):
            return
        # أي رسالة من عميل (غير /start) بتتحول للإدارة، زي رقم الواتساب
        if text and not text.startswith('/') and uid not in ADMINS:
            if not can_contact(uid):            # غير المشترك: رسالته ما بتتحولش للإدارة
                support_only_paid(uid,quiet=True);return
            who,_=_who(uid)
            _notify_admins(f'✉️ رسالة من عميل\nالعميل: {who}\nالـ ID: {uid}\n\n{text[:1500]}\n\nللرد: /r {uid} الرسالة',tid=uid)
            send(uid,'✅ وصلت رسالتك إلى فريق الصفوة، وسنرد عليك في أقرب وقت.',MAIN_MENU)
            return
        send(uid,'أهلًا بك في الصفوة 👑\nستصلك التوصيات هنا فور صدورها. اختر من القائمة:',MAIN_MENU)

def deliver_historical():
    """الرسايل القديمة «توصية مغلقة سابقة» اتلغت: الحصاد القصير (sample_harvest) بقى بديلها.
    أي حاجة لسه في الطابور بتتلغي من غير ما تتبعت."""
    from sqlalchemy import update
    with Session.begin() as db:
        db.execute(update(HistoricalDelivery).where(HistoricalDelivery.status=='queued').values(status='skipped'))
    return


def _deliver_historical_old():
    with Session() as db:
        ids=list(db.scalars(select(HistoricalDelivery.id).where(
            HistoricalDelivery.status=='queued').order_by(HistoricalDelivery.id).limit(25)).all())
    for hid in ids:
        with Session() as db:
            h=db.get(HistoricalDelivery,hid)
            c=db.get(Customer,h.telegram_id)
            if not active(c):
                continue  # Keep queued until account is active.
            target=h.telegram_id
            body=h.payload
        try:
            send(target,body)
            with Session.begin() as db:
                row=db.get(HistoricalDelivery,hid)
                row.status='sent'
                row.sent_at=utcnow()
            time.sleep(.07)
        except Exception as exc:
            err=str(exc)[:300]
            if any(m in err for m in BLOCK_MARKS):
                mark_blocked(target)
                LOG.info('customer %s blocked the bot; stopped sending',target)
            else:
                LOG.warning('historical deliver %s failed: %s',hid,err[:150])
            if any(x in err for x in (' 403 ',' 400 ','blocked','chat not found','deactivated')):
                with Session.begin() as db:
                    db.get(HistoricalDelivery,hid).status='failed'
            elif ' 429 ' in err:
                break

DELIVER_RATE=float(os.getenv('DELIVER_RATE','25'))      # رسالة في الثانية (حد تيليجرام للبوت حوالي ٣٠)
DELIVER_WORKERS=int(os.getenv('DELIVER_WORKERS','8'))


class _Rate:
    """حد السرعة لكل الإرسال مع بعض (مشترك بين كل الخيوط)."""
    def __init__(self,per_sec):
        import threading
        self.gap=1.0/max(per_sec,1);self.next=0.0;self.lock=threading.Lock()
    def wait(self):
        with self.lock:
            now=time.time();t=max(now,self.next);self.next=t+self.gap
        if t>now:time.sleep(t-now)


_RATE=_Rate(DELIVER_RATE)
_PAUSE_UNTIL=[0.0]


def _send_one(tid,text):
    """بيرجّع (الحالة، الخطأ): sent / failed (نهائي) / queued (يتحاول تاني) / blocked."""
    if time.time()<_PAUSE_UNTIL[0]:return 'queued',''
    _RATE.wait()
    try:
        send(tid,text,raw=True);return 'sent',''
    except Exception as e:
        err=str(e)[:300]
        if any(m in err for m in BLOCK_MARKS):return 'blocked',err
        if ' 429 ' in err:
            m=re.search(r'retry_after\D+(\d+)',err)
            _PAUSE_UNTIL[0]=time.time()+(int(m.group(1)) if m else 5)
            return 'queued',err
        if any(x in err for x in (' 403 ',' 400 ','blocked','chat not found','deactivated')):return 'failed',err
        return 'queued',err


def deliver(limit=400):
    """إرسال التوصيات للعملاء بسرعة: كذا رسالة مع بعض (حوالي ٢٥ في الثانية)، بدل واحدة واحدة.
    ترتيب كل عميل محفوظ: كل دفعة فيها رسالة واحدة بس لكل عميل (الأقدم الأول).
    بيرجّع عدد الرسايل اللي اتعاملت."""
    from concurrent.futures import ThreadPoolExecutor
    with Session() as db:
        rows=db.execute(select(Delivery.id,Delivery.event_id,Delivery.telegram_id).where(Delivery.status=='queued')
                        .order_by(Delivery.id).limit(limit*3)).all()
        if not rows:return 0
        seen,batch=set(),[]
        for did,eid,tid in rows:             # رسالة واحدة لكل عميل في الدفعة ← الترتيب عنده مضمون
            if tid in seen:continue
            seen.add(tid);batch.append((did,eid,tid))
            if len(batch)>=limit:break
        blocked=blocked_ids(db)
        tids=[t for _,_,t in batch];eids={e for _,e,_ in batch}
        known=set(db.scalars(select(Customer.telegram_id).where(Customer.telegram_id.in_(tids))).all())
        langs=dict(db.execute(select(CustomerInfo.telegram_id,CustomerInfo.lang).where(CustomerInfo.telegram_id.in_(tids))).all())
        payload=dict(db.execute(select(Event.id,Event.payload).where(Event.id.in_(eids))).all())
    auto=os.environ.get('SIGNAL_LANG_AUTO','1')!='0'
    cache={}
    def text_for(eid,tid):
        lang=langs.get(tid) if auto else 'ar'
        key=(eid,(lang or '')[:2])
        if key not in cache:cache[key]=localize(payload.get(eid,''),lang) if auto else payload.get(eid,'')
        return cache[key]
    jobs,results=[],{}
    for did,eid,tid in batch:
        if tid not in known or tid in blocked:results[did]=('skipped','')
        else:jobs.append((did,tid,text_for(eid,tid)))
    with ThreadPoolExecutor(max_workers=DELIVER_WORKERS) as ex:
        for did,res in zip([j[0] for j in jobs],ex.map(lambda j:_send_one(j[1],j[2]),jobs)):
            results[did]=res
    newly_blocked=[]
    with Session.begin() as write:
        now=utcnow()
        for did,(st,err) in results.items():
            row=write.get(Delivery,did)
            if st=='sent':row.status='sent';row.sent_at=now;row.error=None
            elif st in ('failed','blocked'):row.status='failed';row.error=err
            elif st=='skipped':row.status='skipped'
            elif err:row.error=err
            if st=='blocked':newly_blocked.append(row.telegram_id)
    for tid in newly_blocked:
        mark_blocked(tid);LOG.info('customer %s blocked the bot; stopped sending',tid)
    errs=[e for s_,e in results.values() if s_=='queued' and e]
    if errs:LOG.warning('deliver: %s messages will retry (%s)',len(errs),errs[0][:150])
    sent=sum(1 for s_,_ in results.values() if s_=='sent')
    if sent>=50:LOG.info('deliver: sent %s messages',sent)
    return len(results)


def _deliver_loop():
    """خيط لوحده للإرسال، علشان استقبال رسايل العملاء ما يأخّرش التوصيات ولا العكس."""
    while True:
        try:
            n=deliver()
        except Exception:
            LOG.exception('deliver failed');n=0
        time.sleep(0.3 if n else 1.0)




GIFT_REF=os.getenv('GIFT_REF','gift2027')
GIFT_DAYS=float(os.getenv('GIFT_DAYS','7'))
GIFT_HEAD='🎉 كل عام وأنت بخير!'
_GIFT_RUNNING=[False]


def gift_targets():
    """كل العملاء (مشتركين + تجربة + منتهي) اللي ما خدوش الهدية قبل كده، من غير الحاظرين والإدارة. {tid: مجموعته}"""
    with Session() as db:
        grp=_all_groups(db);old=_old_trials(db,grp)      # نفس عملاء شاشة «اختاري المجموعة» بالظبط
        done=set(db.scalars(select(CreditLedger.telegram_id).where(CreditLedger.kind=='gift',CreditLedger.ref==GIFT_REF)).all())
        blocked=blocked_ids(db)
    base={t:g for t,g in grp.items() if g in ('paid','trial','expired') and t not in ADMINS and t not in old and t not in done}
    gift_targets.blocked=sum(1 for t in base if t in blocked)
    return {t:g for t,g in base.items() if t not in blocked}


def gift_apply(tid,g):
    """يضيف الأسبوع للعميل ويرجّع نص رسالته (أو None لو اتعملت قبل كده)."""
    from common import _ledger, trial_clock_start, grant_days
    with Session.begin() as db:
        if g=='paid':
            if db.scalar(select(CreditLedger.id).where(CreditLedger.telegram_id==tid,CreditLedger.kind=='gift',CreditLedger.ref==GIFT_REF)):return None
            u=grant_days(db,tid,GIFT_REF,GIFT_DAYS,'gift')
            return (f'{GIFT_HEAD}\nبمناسبة العام الجديد 2027، أضفنا إلى اشتراكك أسبوعًا مجانيًا 🎁\n'
                    f'📅 اشتراكك الآن ساري حتى {_fmt_wdate(u)}.')
        if not _ledger(db,tid,GIFT_REF,'gift',0):return None
        c=credit(db,tid)
        if c.balance<=0:c.mode='trial'
        c.updated_at=utcnow()
        now=utcnow();start=trial_clock_start()
        w=db.get(TrialWindow,tid)
        cur=(w.until if w.until.tzinfo else w.until.replace(tzinfo=timezone.utc)) if w and w.until else None
        if cur and cur>now:        # لسه في التجربة ← الأسبوع بيتضاف على آخرها
            w.until=cur+timedelta(days=GIFT_DAYS);ext=True
        else:
            if w:w.started_at=start;w.until=start+timedelta(days=GIFT_DAYS)
            else:db.add(TrialWindow(telegram_id=tid,started_at=start,until=start+timedelta(days=GIFT_DAYS)))
            ext=False
        cu=db.get(Customer,tid)
        if cu:cu.status='active'
        db.flush()
        w=db.get(TrialWindow,tid)
        en=w.until if w.until.tzinfo else w.until.replace(tzinfo=timezone.utc)
        st=w.started_at if w.started_at.tzinfo else w.started_at.replace(tzinfo=timezone.utc)
    head=f'{GIFT_HEAD}\nبمناسبة العام الجديد 2027، أهديناك أسبوعًا مجانيًا من توصيات بوت الصفوة 🎁\n'
    if ext:return head+f'📅 أصبحت تجربتك المجانية سارية حتى {_fmt_wdate(en)}.'
    lines=[f'📅 تبدأ: {_fmt_wdate(st)}'+(' (قبل افتتاح السوق الأمريكي)' if FIRST_PREOPEN else ''),f'📅 تنتهي: {_fmt_wdate(en)}']
    if st>utcnow()+timedelta(minutes=5):lines.append(f'⏳ ستصلك أول توصية يوم {_fmt_wdate(st)} مع توصيات ما قبل افتتاح السوق الأمريكي.')
    return head+'\n'.join(lines)


def gift_send_all(admin):
    if _GIFT_RUNNING[0]:send(admin,'⏳ الإرسال شغال بالفعل، استني لما يخلص.');return
    tg=gift_targets()
    def run():
        _GIFT_RUNNING[0]=True;ok=fail=blocked=0;by={'paid':0,'trial':0,'expired':0}
        try:
            for tid,g in tg.items():
                try:
                    msg=gift_apply(tid,g)
                    if not msg:continue
                    by[g]+=1
                    try:set_expired_commands(tid,False)
                    except Exception:pass
                    _RATE.wait()
                    send(tid,msg,MAIN_MENU);ok+=1
                except Exception as e:
                    if any(m in str(e) for m in BLOCK_MARKS):
                        blocked+=1
                        try:mark_blocked(tid)
                        except Exception:pass
                    else:fail+=1;LOG.warning('gift to %s failed: %s',tid,str(e)[:120])
        finally:
            _GIFT_RUNNING[0]=False
        send(admin,f'🎁 هدية السنة الجديدة خلصت:\n✅ وصلت لـ {ok} عميل\n'
                   f'   مشتركين {by["paid"]} | تجربة {by["trial"]} | منتهي {by["expired"]}\n'
                   f'🚫 حاظرين البوت: {blocked}\n❌ فشل: {fail}')
    import threading
    threading.Thread(target=run,daemon=True,name='gift').start()

def _tg_retry_after(e):
    m=re.search(r"retry_after['\"]?\s*[:=]\s*(\d+)",str(e))
    return int(m.group(1)) if m else None


def sync_bot_profile(report_to=None):
    """وصف البوت والوصف القصير والأوامر بكل لغة: بيقارن باللي على تيليجرام ويغيّر المختلف بس،
    كل طلب لوحده (لو واحد فشل الباقي يكمل)، ولو تيليجرام قال «استنى» بيستنى ويحاول تاني."""
    res=[]
    def do(method,payload,get=None,field=None):
        lc=payload.get('language_code') or 'default'
        for attempt in range(4):
            try:
                if get:
                    cur=call(get,{k:v for k,v in payload.items() if k=='language_code'}) or {}
                    if cur.get(field)==payload[field]:res.append(f'✔️ {method} [{lc}] زي ما هو');return
                call(method,payload);res.append(f'✅ {method} [{lc}] اتحدث');return
            except Exception as e:
                ra=_tg_retry_after(e)
                if ra and attempt<3:
                    LOG.warning('%s [%s]: Telegram says wait %ss',method,lc,ra);time.sleep(min(ra,3600)+1);continue
                LOG.warning('%s [%s] failed: %s',method,lc,str(e)[:200]);res.append(f'❌ {method} [{lc}]: {str(e)[:120]}');return
    do('setChatMenuButton',{'menu_button':{'type':'commands'}})
    langs=((None,'en'),('ar',None),('fa','fa'),('es','es'),('ru','ru')) if UI_LANG_AUTO else tuple((c,None) for c in (None,'ar','fa','es','ru'))
    for code,lang in langs:
        x={'language_code':code} if code else {}
        desc=i18n_ui.DESCRIPTION[lang] if lang else BOT_DESCRIPTION
        short=i18n_ui.SHORT_DESCRIPTION[lang] if lang else BOT_SHORT_DESCRIPTION
        cmds=i18n_ui.commands(BOT_COMMANDS,lang) if lang else BOT_COMMANDS
        do('setMyDescription',{'description':desc,**x},'getMyDescription','description')
        do('setMyShortDescription',{'short_description':short,**x},'getMyShortDescription','short_description')
        do('setMyCommands',{'commands':cmds,**x})
    # اللي على تيليجرام فعلًا دلوقتي (سطر التجربة وسطر التذبذب) — علشان نعرف لو القديم من الجهاز ولا من البوت
    for code in (None,'ar'):
        try:
            d=(call('getMyDescription',{'language_code':code} if code else {}) or {}).get('description','')
            keep=[l for l in d.splitlines() if l.startswith('🎁') or l.startswith('🛡')]
            res.append(f'📄 على تيليجرام [{code or "default"}]: '+' / '.join(keep))
        except Exception as e:res.append(f'📄 [{code or "default"}]: {str(e)[:80]}')
    res.append(f'🗂 i18n_ui: {getattr(i18n_ui,"I18N_VERSION","قديم")} | TRIAL_LEN_DAYS={TRIAL_LEN_DAYS:g}')
    LOG.warning('bot profile sync: %s',' | '.join(res))
    if report_to:
        try:send(report_to,'🔄 تحديث وصف البوت وأوامره:\n'+'\n'.join(res))
        except Exception:pass
    return res

def main():
    import threading
    if not os.getenv('CUSTOMER_BOT_TOKEN'):raise RuntimeError('Set CUSTOMER_BOT_TOKEN')
    call('deleteWebhook',{'drop_pending_updates':False})
    threading.Thread(target=sync_bot_profile,daemon=True,name='profile').start()   # الوصف والأوامر (بيستنى لو تيليجرام قال استنى)
    for a in ADMINS:                        # زرار Menu عند الإدارة: أوامر الإدارة
        try:call('setMyCommands',{'commands':ADMIN_COMMANDS,'scope':{'type':'chat','chat_id':a}})
        except Exception:LOG.warning('admin commands for %s failed',a)
    try:
        on,off=migrate_trial_windows()
        if on or off:LOG.warning('Trial windows: %s still in trial got %s days, %s already ended',on,TRIAL_LEN_DAYS,off)
    except Exception:LOG.exception('trial windows migration failed')
    try:backfill_trials()
    except Exception:LOG.exception('backfill trials failed')
    import threading
    threading.Thread(target=_deliver_loop,daemon=True,name='deliver').start()
    offset=None
    last_check=0
    short_until=0        # لما تيليجرام يرجّع 502 في الانتظار الطويل، نسأل كل ثانية بدل ما نستنى
    fails=0
    while True:
        try:
            if time.time()-last_check>=60:
                last_check=time.time()
                try:check_expiries()
                except Exception:LOG.exception('expiry check failed')
            deliver_historical()
            short=time.time()<short_until
            updates=call('getUpdates',{'offset':offset,'timeout':0 if short else 10,
                                       'allowed_updates':['message','callback_query']},timeout=8 if short else 20)
            if fails:
                if fails>=3: LOG.warning('Telegram polling back after %s failures',fails)
                fails=0
            for u in updates:
                offset=u['update_id']+1
                try:process(u)
                except Exception:LOG.exception('Failed to process update')
            if short and not updates:time.sleep(1)
        except Exception as e:
            fails+=1
            msg=str(e)[:160]
            if any(c in msg for c in (' 502 ',' 503 ',' 504 ','timed out','Timeout','Connection')):
                short_until=time.time()+600          # ١٠ دقايق انتظار قصير
            # انقطاع لحظة بيرجع في المحاولة اللي بعدها: ما نكتبوش. نكتب لو اتكرر ٣ مرات ورا بعض
            if fails==3 or fails%30==0:
                LOG.warning('Polling error (%s): %s',fails,msg)
            time.sleep(1 if fails<5 else 3)
if __name__=='__main__': main()
