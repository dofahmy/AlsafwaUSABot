import os, json, time, requests, logging
TOKEN=os.getenv('CUSTOMER_BOT_TOKEN','')
LOG=logging.getLogger(__name__)
LOCALIZER=None          # i18n_ui.Localizer: رسايل العميل بلغة تطبيقه (بيتحط من bot.py و api.py)

def set_localizer(loc):
    global LOCALIZER
    LOCALIZER=loc

def _loc(chat_id,text,keyboard=None,entities=None):
    if LOCALIZER is None:return text,keyboard,entities
    try:return LOCALIZER.message(chat_id,text,keyboard,entities)
    except Exception:
        LOG.exception('localize failed');return text,keyboard,entities

def call(method, payload=None, timeout=30):
    if not TOKEN: raise RuntimeError('CUSTOMER_BOT_TOKEN missing')
    for i in range(3):   # انقطاع لحظي في الاتصال (قبل ما الطلب يوصل): نحاول تاني مرتين
        try:
            r=requests.post(f'https://api.telegram.org/bot{TOKEN}/{method}',json=payload or {},timeout=timeout)
            break
        except requests.exceptions.ConnectionError:
            if i==2 or method=='getUpdates':raise
            time.sleep(1+i)
    if not r.ok:   # من غير ما التوكن يظهر في اللوج
        raise RuntimeError(f'Telegram {method}: {r.status_code} {r.text[:200]}')
    data=r.json()
    if not data.get('ok'): raise RuntimeError(str(data)[:250])
    return data['result']

def send(chat_id,text,keyboard=None,entities=None,raw=False):
    if not raw:text,keyboard,entities=_loc(chat_id,text,keyboard,entities)
    data={'chat_id':chat_id,'text':text,'disable_web_page_preview':True}
    if entities: data['entities']=entities
    if keyboard: data['reply_markup']={'inline_keyboard':keyboard}
    return call('sendMessage',data)

def send_photo(chat_id,image_bytes,caption='',keyboard=None):
    """صورة من البايتات نفسها (multipart)."""
    if not TOKEN: raise RuntimeError('CUSTOMER_BOT_TOKEN missing')
    caption,keyboard,_=_loc(chat_id,caption,keyboard)
    data={'chat_id':str(chat_id),'caption':caption[:1024]}
    if keyboard: data['reply_markup']=json.dumps({'inline_keyboard':keyboard},ensure_ascii=False)
    r=requests.post(f'https://api.telegram.org/bot{TOKEN}/sendPhoto',data=data,
                    files={'photo':('premarket.png',image_bytes,'image/png')},timeout=60)
    if not r.ok:raise RuntimeError(f'Telegram sendPhoto: {r.status_code} {r.text[:200]}')
    out=r.json()
    if not out.get('ok'): raise RuntimeError(str(out)[:250])
    return out['result']

def send_document(chat_id,data_bytes,filename,caption=''):
    """ملف (زي CSV) من البايتات نفسها."""
    if not TOKEN: raise RuntimeError('CUSTOMER_BOT_TOKEN missing')
    r=requests.post(f'https://api.telegram.org/bot{TOKEN}/sendDocument',data={'chat_id':str(chat_id),'caption':caption[:1024]},
                    files={'document':(filename,data_bytes,'text/csv')},timeout=60)
    if not r.ok:raise RuntimeError(f'Telegram sendDocument: {r.status_code} {r.text[:200]}')
    out=r.json()
    if not out.get('ok'): raise RuntimeError(str(out)[:250])
    return out['result']


def send_markup(chat_id,text,reply_markup):
    """رسالة بأي نوع أزرار (زي زرار مشاركة الرقم اللي تحت خانة الكتابة)."""
    if isinstance(reply_markup,dict):
        rm=dict(reply_markup)
        key='inline_keyboard' if 'inline_keyboard' in rm else ('keyboard' if 'keyboard' in rm else None)
        text,kb,_=_loc(chat_id,text,rm.get(key) if key else None)
        if key:rm[key]=kb
        reply_markup=rm
    else:text,_,_=_loc(chat_id,text)
    return call('sendMessage',{'chat_id':chat_id,'text':text,'reply_markup':reply_markup,'disable_web_page_preview':True})
