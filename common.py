import os, re
from datetime import datetime, timedelta, timezone
from sqlalchemy import func, Float, create_engine, Column, Integer, BigInteger, String, DateTime, Text, Boolean, UniqueConstraint, select
from sqlalchemy.orm import declarative_base, sessionmaker

DATABASE_URL = os.getenv('DATABASE_URL', 'sqlite:///./rajih_customers.db')
if DATABASE_URL.startswith('postgres://'):
    DATABASE_URL = DATABASE_URL.replace('postgres://','postgresql://',1)
engine = create_engine(DATABASE_URL, pool_pre_ping=True, connect_args={'check_same_thread': False} if DATABASE_URL.startswith('sqlite:') else {})
Session = sessionmaker(bind=engine, expire_on_commit=False)
Base = declarative_base()

def utcnow(): return datetime.now(timezone.utc)
class Customer(Base):
    __tablename__='customers'
    telegram_id=Column(BigInteger,primary_key=True)
    username=Column(String(128))
    created_at=Column(DateTime(timezone=True),default=utcnow)
    access_until=Column(DateTime(timezone=True))
    trial_used=Column(Boolean,default=False,nullable=False)
    status=Column(String(24),default='inactive')

class Request(Base):
    __tablename__='activation_requests'
    id=Column(Integer,primary_key=True,autoincrement=True)
    telegram_id=Column(BigInteger,nullable=False,index=True)
    kind=Column(String(20),nullable=False) # trial/subscription
    status=Column(String(20),default='pending',nullable=False)
    created_at=Column(DateTime(timezone=True),default=utcnow)
    decided_at=Column(DateTime(timezone=True))

class Event(Base):
    __tablename__='signal_events'
    id=Column(Integer,primary_key=True,autoincrement=True)
    event_key=Column(String(200),unique=True,nullable=False)
    signal_id=Column(String(120),nullable=False,index=True)
    symbol=Column(String(32),nullable=False)
    kind=Column(String(32),nullable=False)
    payload=Column(Text,nullable=False)
    happened_at=Column(DateTime(timezone=True),default=utcnow)

class Delivery(Base):
    __tablename__='signal_deliveries'
    __table_args__=(UniqueConstraint('event_id','telegram_id',name='uq_delivered_event_customer'),)
    id=Column(Integer,primary_key=True,autoincrement=True)
    event_id=Column(Integer,nullable=False,index=True)
    telegram_id=Column(BigInteger,nullable=False)
    status=Column(String(20),default='queued')
    sent_at=Column(DateTime(timezone=True))
    error=Column(Text)

class CustomerInfo(Base):
    """بيانات العميل من تيليجرام: الاسم واللغة والبريميوم، والرقم لو شاركه بنفسه."""
    __tablename__='customer_info'
    telegram_id=Column(BigInteger,primary_key=True)
    first_name=Column(String(128))
    last_name=Column(String(128))
    lang=Column(String(16))
    premium=Column(Boolean)
    phone=Column(String(32))
    bio=Column(String(256))
    updated_at=Column(DateTime(timezone=True),default=utcnow)

class BlockedCustomer(Base):
    """عميل حظر البوت: ما نحطلوش رسايل لحد ما يرجع يكلّم البوت."""
    __tablename__='blocked_customers'
    telegram_id=Column(BigInteger,primary_key=True)
    blocked_at=Column(DateTime(timezone=True),default=utcnow)

BLOCK_MARKS=('blocked by the user','user is deactivated','chat not found','bot was kicked')

def blocked_ids(db):
    return set(db.scalars(select(BlockedCustomer.telegram_id)).all())

def mark_blocked(tid):
    with Session.begin() as db:
        if not db.get(BlockedCustomer,tid): db.add(BlockedCustomer(telegram_id=tid))

def unmark_blocked(tid):
    with Session.begin() as db:
        row=db.get(BlockedCustomer,tid)
        if row: db.delete(row)

class HistoricalDelivery(Base):
    """Durable, per-customer queue for already-closed recommendations sent after activation."""
    __tablename__='historical_deliveries'
    __table_args__=(UniqueConstraint('telegram_id','signal_id',name='uq_historical_customer_signal'),)
    id=Column(Integer,primary_key=True,autoincrement=True)
    telegram_id=Column(BigInteger,nullable=False,index=True)
    signal_id=Column(String(120),nullable=False)
    payload=Column(Text,nullable=False)
    status=Column(String(20),default='queued',nullable=False)
    sent_at=Column(DateTime(timezone=True))

class Payment(Base):
    __tablename__='external_payments'
    id=Column(Integer,primary_key=True)
    provider=Column(String(40),nullable=False)
    provider_payment_id=Column(String(180),unique=True,nullable=False)
    telegram_id=Column(BigInteger,nullable=False)
    period_days=Column(Integer,nullable=False)
    confirmed_at=Column(DateTime(timezone=True),default=utcnow)

class PremarketPost(Base):
    """صورة «نظرة قبل الافتتاح» وتعليقها (آخر كام يوم بس)."""
    __tablename__='premarket_posts'
    id=Column(Integer,primary_key=True,autoincrement=True)
    day=Column(String(10),nullable=False,index=True)
    caption=Column(Text,nullable=False)
    image_b64=Column(Text,nullable=False)
    created_at=Column(DateTime(timezone=True),default=utcnow)

class Credit(Base):
    """رصيد العميل بعدد التوصيات (بدل المدة)."""
    __tablename__='credits'
    telegram_id=Column(BigInteger,primary_key=True)
    mode=Column(String(12),default='none',nullable=False)    # none / trial / paid
    balance=Column(Integer,default=0,nullable=False)          # توصيات مدفوعة متبقية
    trial_wins=Column(Integer,default=0,nullable=False)       # توصيات ناجحة خلال التجربة
    updated_at=Column(DateTime(timezone=True),default=utcnow)

class TrialPhone(Base):
    """رقم الموبايل اللي اتفعّلت بيه تجربة مجانية — كل رقم تجربة واحدة بس."""
    __tablename__='trial_phones'
    phone=Column(String(32),primary_key=True)
    telegram_id=Column(BigInteger,nullable=False,index=True)
    created_at=Column(DateTime(timezone=True),default=utcnow)

class CreditLedger(Base):
    """كل حركة على الرصيد (شراء، خصم، تعويض، نجاح في التجربة) — حركة واحدة بس لكل توصية ونوع."""
    __tablename__='credit_ledger'
    __table_args__=(UniqueConstraint('telegram_id','ref','kind',name='uq_credit_ref_kind'),)
    id=Column(Integer,primary_key=True,autoincrement=True)
    telegram_id=Column(BigInteger,nullable=False,index=True)
    ref=Column(String(180),nullable=False)          # signal_id أو رقم الدفعة
    kind=Column(String(24),nullable=False)          # charge / refund_cancel / refund_stop / purchase / trial_win / admin
    delta=Column(Integer,default=0,nullable=False)
    created_at=Column(DateTime(timezone=True),default=utcnow)

class ExpertRequest(Base):
    """طلب متابعة مع خبير: العميل بيطلبه من زرار في القايمة (حتى لو تجربته أو رصيده خلص)."""
    __tablename__='expert_requests'
    id=Column(Integer,primary_key=True,autoincrement=True)
    telegram_id=Column(BigInteger,nullable=False,index=True)
    whatsapp=Column(String(32))                      # الرقم اللي كتبه بكود الدولة (من غير +)
    created_at=Column(DateTime(timezone=True),default=utcnow)

class MonthlySub(Base):
    """الاشتراك الشهري: من لحظة التفعيل لنفس اليوم والساعة في الشهر اللي بعده."""
    __tablename__='monthly_subs'
    telegram_id=Column(BigInteger,primary_key=True)
    started_at=Column(DateTime(timezone=True),default=utcnow)
    until=Column(DateTime(timezone=True),nullable=False)
    updated_at=Column(DateTime(timezone=True),default=utcnow)

class TrialHold(Base):
    """التجربة بتكمّل بعد الـ٥ نجاحات لحد ما إجمالي العائد يوصل TRIAL_MIN_RETURN٪ (قرار ٢٤ ديسمبر)."""
    __tablename__='trial_holds'
    telegram_id=Column(BigInteger,primary_key=True)
    hold=Column(Boolean,default=True,nullable=False)     # True = لسه في التجربة لحد ما العائد يوصل
    trial_ret=Column(Float)                              # إجمالي عائد التوصيات المقفولة في التجربة
    updated_at=Column(DateTime(timezone=True),default=utcnow)

class TrialWindow(Base):
    """التجربة المجانية بالمدة (قرار ١ يناير ٢٠٢٧): العميل بيستلم التوصيات لحد until."""
    __tablename__='trial_windows'
    telegram_id=Column(BigInteger,primary_key=True)
    started_at=Column(DateTime(timezone=True),default=utcnow)
    until=Column(DateTime(timezone=True),nullable=False)

class LastSeen(Base):
    """آخر مرة العميل كتب أو داس زرار في البوت (تيليجرام مش بيدّي للبوت حالة الأونلاين نفسها)."""
    __tablename__='last_seen'
    telegram_id=Column(BigInteger,primary_key=True)
    seen_at=Column(DateTime(timezone=True),default=utcnow,index=True)
    action=Column(String(64))

Base.metadata.create_all(engine)

TRIAL_MIN_RETURN=float(os.getenv('TRIAL_MIN_RETURN','30'))   # ٠ = التجربة تخلص بالـ٥ نجاحات بس
TRIAL_WINS=int(os.getenv('TRIAL_WINS','5'))        # التجربة المجانية = عدد التوصيات الناجحة (لو TRIAL_LEN_DAYS = 0)
# التجربة المجانية بالمدة: عدد الأيام من التفعيل (٠ = النظام القديم: ٥ نجاحات + لحد ما العائد يوصل TRIAL_MIN_RETURN)
TRIAL_LEN_DAYS=float(os.getenv('TRIAL_LEN_DAYS','7'))


def trial_until(db, tid):
    """نهاية التجربة بالمدة (aware) أو None."""
    w=db.get(TrialWindow,tid)
    if not w or not w.until:return None
    return w.until if w.until.tzinfo else w.until.replace(tzinfo=timezone.utc)


def trial_clock_start(now=None):
    """الأسبوع بيتحسب من أول توصيات قبل الافتتاح اللي هتوصل العميل: لو انضم قبل ٩:٣٠ نيويورك في يوم شغل ← من دلوقتي،
    وإلا ← من ٧ الصبح نيويورك أول يوم شغل بعده (لأن أول توصية ليه لازم تكون قبل الافتتاح)."""
    from zoneinfo import ZoneInfo
    NY=ZoneInfo('America/New_York')
    now=now or utcnow();ny=now.astimezone(NY)
    if ny.weekday()<5 and (ny.hour,ny.minute)<(9,30):return now
    d=ny.date()+timedelta(days=1)
    while d.weekday()>=5:d+=timedelta(days=1)
    return datetime(d.year,d.month,d.day,7,0,tzinfo=NY).astimezone(timezone.utc)


def set_trial_window(db, tid, days=None):
    """تبدأ/تتجدد التجربة بالمدة: من أول توصيات قبل الافتتاح (والعميل بيقدر يفتح البوت من دلوقتي)."""
    days=TRIAL_LEN_DAYS if days is None else days
    now=trial_clock_start();w=db.get(TrialWindow,tid)
    if w:w.started_at=now;w.until=now+timedelta(days=days)
    else:db.add(TrialWindow(telegram_id=tid,started_at=now,until=now+timedelta(days=days)))
    db.flush()
PACKAGE_SIZE=int(os.getenv('PACKAGE_SIZE','10'))   # كل باقة = ١٠ توصيات


def credit(db, tid):
    c=db.get(Credit,tid)
    if not c:
        c=Credit(telegram_id=tid,mode='none',balance=0,trial_wins=0);db.add(c);db.flush()
    return c


def _aware(d):
    return d.replace(tzinfo=timezone.utc) if d is not None and d.tzinfo is None else d


def monthly_until(db, tid):
    """نهاية الاشتراك الشهري لو لسه ساري، وإلا None."""
    m=db.get(MonthlySub,tid)
    now=utcnow()
    if m and _aware(m.until)>now and not (m.started_at and _aware(m.started_at)>now):return _aware(m.until)
    return None


def add_months(d, n=1):
    """نفس اليوم والساعة بعد n شهر (٣١ يناير ← ٢٨ أو ٢٩ فبراير)."""
    import calendar
    y,mo=d.year,d.month+n
    y+=(mo-1)//12;mo=(mo-1)%12+1
    return d.replace(year=y,month=mo,day=min(d.day,calendar.monthrange(y,mo)[1]))


def grant_month(db, tid, ref, months=1, kind='month'):
    """تفعيل/تجديد الاشتراك الشهري. لو ساري بيتمد من نهايته، وإلا من دلوقتي. مرة واحدة بس لكل مرجع (رقم الدفعة)."""
    cust=db.get(Customer,tid)
    if not _ledger(db,tid,ref,kind,0):
        m=db.get(MonthlySub,tid)
        return _aware(m.until) if m else None
    now=utcnow()
    m=db.get(MonthlySub,tid)
    base=_aware(m.until) if m and _aware(m.until)>now else now
    until=add_months(base,months)
    if m:
        if _aware(m.until)<=now:m.started_at=now
        m.until=until;m.updated_at=now
    else:
        db.add(MonthlySub(telegram_id=tid,started_at=now,until=until,updated_at=now))
    c=credit(db,tid)
    if c.mode!='paid':c.mode='paid'
    c.updated_at=now
    if cust and cust.status!='expired':cust.status='active'
    db.flush()
    return until


def grant_days(db, tid, ref, days=7, kind='week'):
    """اشتراك بعدد أيام (زي تمديد التجربة أسبوع): زي الشهري بالظبط بس بالأيام. مرة واحدة بس لكل مرجع."""
    cust=db.get(Customer,tid)
    if not _ledger(db,tid,ref,kind,0):
        m=db.get(MonthlySub,tid)
        return _aware(m.until) if m else None
    now=utcnow()
    m=db.get(MonthlySub,tid)
    base=_aware(m.until) if m and _aware(m.until)>now else now
    until=base+timedelta(days=days)
    if m:
        if _aware(m.until)<=now:m.started_at=now
        m.until=until;m.updated_at=now
    else:
        db.add(MonthlySub(telegram_id=tid,started_at=now,until=until,updated_at=now))
    c=credit(db,tid)
    if c.mode!='paid':c.mode='paid'
    c.updated_at=now
    if cust and cust.status!='expired':cust.status='active'
    db.flush()
    return until


def grant_period(db, tid, start, until, ref):
    """اشتراك لفترة محددة (من يوم لـ يوم) — بيستبدل أي اشتراك شهري قبله. البداية ممكن تكون في المستقبل."""
    cust=db.get(Customer,tid)
    _ledger(db,tid,ref,'period_admin',0)
    now=utcnow()
    m=db.get(MonthlySub,tid)
    if m:
        m.started_at=start;m.until=until;m.updated_at=now
    else:
        db.add(MonthlySub(telegram_id=tid,started_at=start,until=until,updated_at=now))
    c=credit(db,tid)
    if c.mode!='paid':c.mode='paid'
    c.updated_at=now
    if cust:cust.status='active'
    db.flush()
    return until


def stop_month(db, tid):
    m=db.get(MonthlySub,tid)
    if m:m.until=utcnow();m.updated_at=utcnow()


def eligible(db, tid):
    """العميل يستلم توصيات جديدة؟ اشتراك شهري ساري، أو رصيد مدفوع > 0، أو في التجربة ولسه ما وصلش لـ TRIAL_WINS توصية ناجحة."""
    if monthly_until(db,tid):return True
    c=db.get(Credit,tid)
    if not c:return False
    if c.balance>0:return True
    if c.mode=='trial' and TRIAL_LEN_DAYS>0:
        u=trial_until(db,tid);return bool(u and u>utcnow())
    if c.mode=='trial' and c.trial_wins<TRIAL_WINS:return True
    if c.mode=='trial' and TRIAL_MIN_RETURN>0:
        h=db.get(TrialHold,tid)
        return bool(h and h.hold)
    return False


TRIAL_GROUPS=int(os.getenv('TRIAL_GROUPS','3'))     # عملاء التجربة مقسومين مجموعات؛ كل توصية بتروح لكل المجموعات ما عدا واحدة بالدور (1 = مقفول)


def trial_group(tid):
    return int(tid)%TRIAL_GROUPS if TRIAL_GROUPS>1 else 0


def is_trial_only(db, tid):
    """عميل في التجربة بس: مش مشترك شهري ومعندوش رصيد مدفوع."""
    c=db.get(Credit,tid)
    return bool(c and c.mode=='trial' and c.balance<=0 and not monthly_until(db,tid))


def trial_rotation_skip(db):
    """المجموعة اللي التوصية الجديدة مش هتروحلها: بالدور على كل التوصيات (مش متعلّقة بنتيجة أي توصية)."""
    if TRIAL_GROUPS<=1:return None
    n=db.scalar(select(func.count(Event.id)).where(Event.kind=='open')) or 0     # التوصية الجديدة نفسها متسجّلة قبل النداء
    return (n-1+TRIAL_GROUPS-1)%TRIAL_GROUPS


TRIAL_ALL_MEDIUM_SUB1=os.getenv('TRIAL_ALL_MEDIUM_SUB1','1')!='0'   # توصية سعرها تحت 1$ في يوم تذبذب «متوسط» ← لكل مجموعات التجربة


def rotation_exempt(payload):
    """التوصية دي تروح لكل مجموعات التجربة (من غير تناوب)؟
    القاعدة: مستوى التذبذب (أو المخاطرة في الصيغة القديمة) «متوسط» + سعر الشراء أقل من 1$.
    (على السنة كلها: الأسهم تحت الدولار في الأيام المتوسطة متوسطها +6.8٪ مقابل +1.2٪ للي بين 1 و3$، وثابت في نصّين السنة.)"""
    if not TRIAL_ALL_MEDIUM_SUB1 or not payload:return False
    if not re.search(r'مستوى (?:التذبذب|المخاطرة): متوسط',payload):return False
    m=re.search(r'سعر الشراء[^\d\n]{0,12}(\d+(?:\.\d+)?)',payload)
    try:return bool(m) and float(m.group(1))<1
    except ValueError:return False


def release_trial_hold(db, tid):
    """إنهاء التجربة يدوي (إيقاف من الإدارة) أو لما العائد يوصل: الشرط ما يرجعش تاني للعميل ده."""
    h=db.get(TrialHold,tid)
    if h:h.hold=False;h.updated_at=utcnow()
    else:db.add(TrialHold(telegram_id=tid,hold=False,updated_at=utcnow()))


def active(customer):
    if not customer:return False
    with Session() as s:
        return eligible(s,customer.telegram_id)


def has_purchased(db, tid):
    return bool(db.scalar(select(CreditLedger.id).where(CreditLedger.telegram_id==tid,CreditLedger.kind.in_(('purchase','admin','month','month_admin')))))


def _ledger(db, tid, ref, kind, delta):
    """حركة على الرصيد مرة واحدة بس لنفس (العميل، المرجع، النوع). بترجّع False لو اتعملت قبل كده."""
    if db.scalar(select(CreditLedger.id).where(CreditLedger.telegram_id==tid,CreditLedger.ref==ref,CreditLedger.kind==kind)):
        return False
    db.add(CreditLedger(telegram_id=tid,ref=ref,kind=kind,delta=delta));db.flush()
    return True


def add_credits(db, tid, n, ref, kind='purchase'):
    """شراء أو إضافة من الإدارة: n توصية زيادة على الرصيد."""
    cust=db.get(Customer,tid)
    c=credit(db,tid)
    if not _ledger(db,tid,ref,kind,n):return c.balance
    c.balance+=n;c.mode='paid';c.updated_at=utcnow()
    if cust and cust.status!='expired':cust.status='active'   # المنتهي بيرجع من فحص البوت (بيرجّع القوايم كمان)
    return c.balance


def start_trial(db, customer):
    c=credit(db,customer.telegram_id)
    c.mode='trial';c.trial_wins=0;c.updated_at=utcnow()
    customer.trial_used=True;customer.status='active'
    if TRIAL_LEN_DAYS>0:set_trial_window(db,customer.telegram_id)


def apply_signal_event(db, kind, signal_id, recipients):
    """خصم/تعويض الرصيد حسب الحدث. بيرجّع العملا اللي رصيدهم وصل ٢ (للتنبيه).
    open: خصم توصية من الرصيد المدفوع (المجاني في التجربة).
    cancelled: التوصية ما اتفعلتش ← ترجع للرصيد.
    stop: التوصية خسرت ← تعويض بتوصية.
    target1: في التجربة ← تتحسب توصية ناجحة."""
    low=[]
    for tid in set(recipients):
        c=credit(db,tid)
        charged=bool(db.scalar(select(CreditLedger.id).where(CreditLedger.telegram_id==tid,CreditLedger.ref==signal_id,
                                                             CreditLedger.kind=='charge')))
        if kind=='open':
            if monthly_until(db,tid):continue          # المشترك الشهري: التوصية ما بتتخصمش من رصيده
            if c.balance>0 and _ledger(db,tid,signal_id,'charge',-1):
                c.balance-=1
                if c.balance==2:low.append(tid)
        elif kind=='cancelled':
            if charged and _ledger(db,tid,signal_id,'refund_cancel',1):c.balance+=1
            elif not charged and c.mode=='trial':_ledger(db,tid,signal_id,'trial_cancel',0)
        elif kind=='stop':
            if charged and _ledger(db,tid,signal_id,'refund_stop',1):c.balance+=1
        elif kind=='target1':
            if not charged and c.mode=='trial' and _ledger(db,tid,signal_id,'trial_win',0):
                c.trial_wins+=1
                # النجاح الخامس: التجربة بتكمّل لحد ما إجمالي العائد يوصل TRIAL_MIN_RETURN٪ (مرة واحدة بس لكل عميل)
                if c.trial_wins>=TRIAL_WINS and TRIAL_MIN_RETURN>0 and TRIAL_LEN_DAYS<=0 and not db.get(TrialHold,tid):
                    db.add(TrialHold(telegram_id=tid,hold=True,updated_at=utcnow()));db.flush()
        c.updated_at=utcnow()
    return low

def grant(db, customer, days, kind):
    base=customer.access_until if active(customer) else utcnow()
    if base.tzinfo is None: base=base.replace(tzinfo=timezone.utc)
    customer.access_until=base+timedelta(days=days)
    customer.status='active'
    if kind=='trial': customer.trial_used=True
    db.add(customer)
    return customer.access_until


CLOSED_KINDS=('target2','target3','target4','trail','eod_rest','breakeven','stop','eod','exit_entry')
REPLAY_MARKS=('Replay','replay_','أرشيف إعادة فحص','اختبار تاريخي')


def is_replay(text):
    """أحداث اتبعتت من إعادة/اختبار قديم مش من الماسح الحي — ما بتتعرضش للعملا."""
    return any(m in (text or '') for m in REPLAY_MARKS)


def queue_recent_closed(db, telegram_id, limit=4):
    """آخر {limit} توصيات مغلقة ناجحة (وصلت للهدف الأول على الأقل) من الماسح الحي — للعرض بس — من الأقدم للأحدث."""
    endings=db.scalars(select(Event).where(Event.kind.in_(CLOSED_KINDS))
                       .order_by(Event.id.desc())).all()
    picked=[]
    seen=set()
    for end in endings:
        sid=end.signal_id
        if sid in seen or is_replay(end.payload): continue
        seen.add(sid)
        exists=db.scalar(select(HistoricalDelivery.id).where(
            HistoricalDelivery.telegram_id==telegram_id,
            HistoricalDelivery.signal_id==sid))
        if exists:continue
        opening=db.scalar(select(Event).where(Event.signal_id==sid,Event.kind=='open')
                          .order_by(Event.id.asc()).limit(1))
        if not opening or is_replay(opening.payload):continue
        # ناجحة بس: وصلت للهدف الأول على الأقل (من غير وقف الخسارة ولا اللي اتقفلت آخر اليوم من غير هدف)
        hit=db.scalar(select(Event.id).where(Event.signal_id==sid,Event.kind.in_(('target1','target2','target3','target4'))).limit(1))
        if not hit:continue
        picked.append((end,opening))
        if len(picked)>=limit:break
    added=0
    for end,opening in reversed(picked):          # الأقدم الأول، والأحدث في الآخر
        sid=end.signal_id
        parts=['📚 توصية مغلقة سابقة — للعرض فقط',
               '⚠️ ليست إشارة دخول جديدة',
               f'السهم: {end.symbol}',
               f'معرّف التوصية: {sid}']
        parts.extend(['', '📈 إشارة الدخول الأصلية:', opening.payload])
        parts.extend(['', '🏁 آخر تحديث لإغلاق التوصية:', end.payload])
        content='\n'.join(parts)
        if len(content)>3900:
            header='\n'.join(parts[:4])
            content=f'{header}\n\n📈 إشارة الدخول الأصلية:\n{opening.payload[:1400]}\n\n🏁 آخر تحديث للإغلاق:\n{end.payload[:1400]}'
        db.add(HistoricalDelivery(telegram_id=telegram_id,signal_id=sid,payload=content))
        added+=1
    return added


def migrate_trial_windows():
    """مرة عند التشغيل (لما التجربة بالمدة): عملاء التجربة اللي مالهمش مدة —
    اللي لسه في التجربة بالنظام القديم ياخدوا المدة كاملة من دلوقتي، واللي خلصت تجربتهم تفضل خالصة."""
    if TRIAL_LEN_DAYS<=0:return 0,0
    now=utcnow();on=off=0
    with Session.begin() as db:
        have=set(db.scalars(select(TrialWindow.telegram_id)).all())
        holds={h.telegram_id:h.hold for h in db.scalars(select(TrialHold)).all()}
        for c in db.scalars(select(Credit).where(Credit.mode=='trial')).all():
            if c.telegram_id in have:continue
            still=c.trial_wins<TRIAL_WINS or (TRIAL_MIN_RETURN>0 and holds.get(c.telegram_id))
            db.add(TrialWindow(telegram_id=c.telegram_id,started_at=now,until=now+timedelta(days=TRIAL_LEN_DAYS) if still else now))
            if still:on+=1
            else:off+=1
    return on,off
