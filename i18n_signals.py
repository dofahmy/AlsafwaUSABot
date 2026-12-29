# -*- coding: utf-8 -*-
"""
ترجمة رسايل التوصيات لعملاء البوت بلغة تطبيق تيليجرام بتاعهم.

الماسح بيبعت الرسالة بالعربي. هنا بنترجمها وقت التوصيل للعميل:
  عربي                   ← عربي زي ما هي
  فارسي / إسباني / روسي  ← بلغته
  أي لغة تانية أو مش معروفة ← إنجليزي
لو فضل أي حرف عربي بعد الترجمة (يعني فيه جملة جديدة في الماسح ما اتضافتش هنا)، الرسالة بتتبعت
بالعربي زي ما هي، علشان العميل ما يستلمش رسالة نصها مترجم ونصها لأ.
"""
import re
import logging

LOG = logging.getLogger(__name__)
LANGS = ("en", "fa", "es", "ru")
_AR = re.compile(r"[؀-ۿ]")
N = r"([^\s،)]+)"          # رقم أو سعر أو نسبة (0.796 / +12.00% / —)

LEVELS = {
    "الهدف الأول": {"en": "Target 1", "fa": "هدف اول", "es": "objetivo 1", "ru": "цель 1"},
    "الهدف الثاني": {"en": "Target 2", "fa": "هدف دوم", "es": "objetivo 2", "ru": "цель 2"},
    "الهدف الثالث": {"en": "Target 3", "fa": "هدف سوم", "es": "objetivo 3", "ru": "цель 3"},
    "الهدف الرابع": {"en": "Target 4", "fa": "هدف چهارم", "es": "objetivo 4", "ru": "цель 4"},
}
LV = "(الهدف الأول|الهدف الثاني|الهدف الثالث|الهدف الرابع)"
RISK = {"منخفض": {"en": "Low", "fa": "کم", "es": "Bajo", "ru": "Низкий"},
        "متوسط": {"en": "Medium", "fa": "متوسط", "es": "Medio", "ru": "Средний"},
        "مرتفع": {"en": "High", "fa": "زیاد", "es": "Alto", "ru": "Высокий"}}

# (نمط عربي، {لغة: ترجمة}) — بالترتيب: الجمل الطويلة اللي فيها أرقام الأول، وبعدها العبارات الثابتة.
# {1} {2} ... = الأرقام/الأسماء اللي اتمسكت من النمط. {L1} = اسم الهدف مترجم.
RULES = [
    # ---- رسالة التوصية ----
    (r"✨ بوت الصفوة للسوق الأمريكي \| فرصة شراء",
     {"en": "✨ Al-Safwa Bot — US Market | Buy opportunity",
      "fa": "✨ ربات الصفوه — بازار آمریکا | فرصت خرید",
      "es": "✨ Bot Al-Safwa — Mercado de EE. UU. | Oportunidad de compra",
      "ru": "✨ Бот Al-Safwa — рынок США | Возможность покупки"}),
    (r"⏳ السعر الآن " + N + r" أعلى من سعر الشراء\. ستُفعَّل التوصية عند نزول السعر إلى سعر الشراء " + N + r"، وسنبلغكم حينها\.",
     {"en": "⏳ The price is now {1}, above the entry price. The signal will be activated when the price drops to the entry price {2}, and we will notify you then.",
      "fa": "⏳ قیمت فعلی {1} بالاتر از قیمت خرید است. توصیه وقتی فعال می‌شود که قیمت به قیمت خرید {2} برسد و همان موقع به شما اطلاع می‌دهیم.",
      "es": "⏳ El precio actual es {1}, por encima del precio de compra. La señal se activará cuando el precio baje al precio de compra {2} y te avisaremos.",
      "ru": "⏳ Сейчас цена {1}, выше цены покупки. Сигнал активируется, когда цена опустится до цены покупки {2}, и мы сообщим вам об этом."}),
    (r"🕒 " + N + r" بتوقيت نيويورك",
     {"en": "🕒 {1} New York time", "fa": "🕒 {1} به وقت نیویورک", "es": "🕒 {1} hora de Nueva York",
      "ru": "🕒 {1} по нью-йоркскому времени"}),
    (r"⚠️ مستوى المخاطرة: (منخفض|متوسط|مرتفع)",
     {"en": "⚠️ Risk level: {R1}", "fa": "⚠️ سطح ریسک: {R1}", "es": "⚠️ Nivel de riesgo: {R1}", "ru": "⚠️ Уровень риска: {R1}"}),
    (r"⚠️ مستوى التذبذب: (منخفض|متوسط|مرتفع)",
     {"en": "⚠️ Volatility level: {R1}", "fa": "⚠️ سطح نوسان: {R1}", "es": "⚠️ Nivel de volatilidad: {R1}", "ru": "⚠️ Уровень волатильности: {R1}"}),
    # ---- الأهداف ----
    (r"(🎯+|🏆) تحقق " + LV + r" \(" + N + r"\)",
     {"en": "{1} {L2} reached ({3})", "fa": "{1} {L2} محقق شد ({3})", "es": "{1} ¡Se alcanzó el {L2}! ({3})",
      "ru": "{1} Достигнута {L2} ({3})"}),
    (r"2️⃣ إذا بعت جزءًا: اترك الوقف كما هو " + N + r" وانتظر الهدف الثاني " + N,
     {"en": "2️⃣ If you sold part: keep the stop where it is at {1} and wait for Target 2 at {2}",
      "fa": "2️⃣ اگر بخشی را فروختید: حد ضرر را روی {1} نگه دارید و منتظر هدف دوم {2} بمانید",
      "es": "2️⃣ Si vendiste una parte: mantén el stop en {1} y espera el objetivo 2 en {2}",
      "ru": "2️⃣ Если продали часть: оставьте стоп на {1} и ждите цель 2 на {2}"}),
    (r"2️⃣ إذا بعت جزءًا: ارفع الوقف إلى سعر الشراء " + N + r" وانتظر الهدف الثاني " + N,
     {"en": "2️⃣ If you sold part: move the stop to the entry price {1} and wait for Target 2 at {2}",
      "fa": "2️⃣ اگر بخشی را فروختید: حد ضرر را به قیمت خرید {1} ببرید و منتظر هدف دوم {2} بمانید",
      "es": "2️⃣ Si vendiste una parte: sube el stop al precio de compra {1} y espera el objetivo 2 en {2}",
      "ru": "2️⃣ Если продали часть: перенесите стоп на цену покупки {1} и ждите цель 2 на {2}"}),
    (r"بِع جزءًا آخر من الكمية، وارفع الوقف إلى " + LV + " " + N + r"، وانتظر " + LV + " " + N,
     {"en": "Sell another part of your position, move the stop to {L1} at {2}, and wait for {L3} at {4}",
      "fa": "بخش دیگری از سهم را بفروشید، حد ضرر را به {L1} {2} ببرید و منتظر {L3} {4} بمانید",
      "es": "Vende otra parte de la posición, sube el stop al {L1} en {2} y espera el {L3} en {4}",
      "ru": "Продайте ещё часть позиции, перенесите стоп на {L1} ({2}) и ждите {L3} ({4})"}),
    (r"1️⃣ إذا بعت الكمية كلها عند الهدف الأول: صفقتك مغلقة بربح " + N + " ✅",
     {"en": "1️⃣ If you sold everything at Target 1: your trade is closed with a profit of {1} ✅",
      "fa": "1️⃣ اگر کل سهم را در هدف اول فروختید: معامله شما با سود {1} بسته شده است ✅",
      "es": "1️⃣ Si vendiste todo en el objetivo 1: tu operación está cerrada con una ganancia de {1} ✅",
      "ru": "1️⃣ Если вы продали всё на цели 1: сделка закрыта с прибылью {1} ✅"}),
    (r"1️⃣ إذا بعت الكمية كلها: تم إغلاق الصفقة بربح ✅",
     {"en": "1️⃣ If you sold everything: the trade is closed with a profit ✅",
      "fa": "1️⃣ اگر کل سهم را فروختید: معامله با سود بسته شد ✅",
      "es": "1️⃣ Si vendiste todo: la operación está cerrada con ganancia ✅",
      "ru": "1️⃣ Если вы продали всё: сделка закрыта с прибылью ✅"}),
    (r"2️⃣ إذا بعت جزءًا: الباقي خرج على وقف الخسارة \(" + N + r"\)",
     {"en": "2️⃣ If you sold part: the rest exited at the stop loss ({1})",
      "fa": "2️⃣ اگر بخشی را فروختید: باقی‌مانده با حد ضرر خارج شد ({1})",
      "es": "2️⃣ Si vendiste una parte: el resto salió en el stop loss ({1})",
      "ru": "2️⃣ Если продали часть: остаток закрыт по стоп-лоссу ({1})"}),
    (r"2️⃣ إذا بعت جزءًا: الباقي خرج على سعر الشراء والربح محفوظ ✅",
     {"en": "2️⃣ If you sold part: the rest exited at the entry price and your profit is secured ✅",
      "fa": "2️⃣ اگر بخشی را فروختید: باقی‌مانده با قیمت خرید خارج شد و سود شما حفظ شد ✅",
      "es": "2️⃣ Si vendiste una parte: el resto salió al precio de compra y la ganancia está asegurada ✅",
      "ru": "2️⃣ Если продали часть: остаток закрыт по цене покупки, прибыль сохранена ✅"}),
    (r"تم إغلاق الصفقة بالكامل بربح ✅",
     {"en": "The trade is fully closed with a profit ✅", "fa": "معامله به طور کامل با سود بسته شد ✅",
      "es": "La operación está cerrada por completo con ganancia ✅", "ru": "Сделка полностью закрыта с прибылью ✅"}),
    # ---- التفعيل والإلغاء ----
    (r"✅ تم تفعيل التوصية — وصل السعر إلى سعر الشراء " + N,
     {"en": "✅ Signal activated — the price reached the entry price {1}",
      "fa": "✅ توصیه فعال شد — قیمت به قیمت خرید {1} رسید",
      "es": "✅ Señal activada — el precio llegó al precio de compra {1}",
      "ru": "✅ Сигнал активирован — цена дошла до цены покупки {1}"}),
    (r"🚫 توصية ملغية لعدم تفعيل سعر الشراء",
     {"en": "🚫 Signal cancelled — the entry price was not reached", "fa": "🚫 توصیه لغو شد — قیمت خرید فعال نشد",
      "es": "🚫 Señal cancelada — no se alcanzó el precio de compra", "ru": "🚫 Сигнал отменён — цена покупки не была достигнута"}),
    (r"\(وصل السعر إلى الهدف الأول قبل نزوله إلى سعر الشراء " + N + r"\)",
     {"en": "(The price reached Target 1 before dropping to the entry price {1})",
      "fa": "(قیمت قبل از رسیدن به قیمت خرید {1} به هدف اول رسید)",
      "es": "(El precio llegó al objetivo 1 antes de bajar al precio de compra {1})",
      "ru": "(Цена дошла до цели 1, не опустившись до цены покупки {1})"}),
    (r"\(اقترب إغلاق السوق دون نزول السعر إلى سعر الشراء " + N + r"\)",
     {"en": "(The market is about to close and the price did not drop to the entry price {1})",
      "fa": "(بازار در حال بسته شدن است و قیمت به قیمت خرید {1} نرسید)",
      "es": "(El mercado está por cerrar y el precio no bajó al precio de compra {1})",
      "ru": "(Рынок скоро закроется, а цена не опустилась до цены покупки {1})"}),
    (r"\(انتهى اليوم دون نزول السعر إلى سعر الشراء " + N + r"\)",
     {"en": "(The day ended without the price dropping to the entry price {1})",
      "fa": "(روز تمام شد و قیمت به قیمت خرید {1} نرسید)",
      "es": "(El día terminó sin que el precio bajara al precio de compra {1})",
      "ru": "(День закончился, а цена не опустилась до цены покупки {1})"}),
    # ---- الوقف والرجوع ----
    (r"⛔ ضرب وقف الخسارة " + N + r" بعد تحقيق الهدف الأول",
     {"en": "⛔ Stop loss {1} hit after Target 1 was reached",
      "fa": "⛔ حد ضرر {1} بعد از رسیدن به هدف اول فعال شد",
      "es": "⛔ Se activó el stop loss {1} después de alcanzar el objetivo 1",
      "ru": "⛔ Сработал стоп-лосс {1} после достижения цели 1"}),
    (r"⛔ ضرب وقف الخسارة \(" + N + r"\)",
     {"en": "⛔ Stop loss hit ({1})", "fa": "⛔ حد ضرر فعال شد ({1})", "es": "⛔ Se activó el stop loss ({1})",
      "ru": "⛔ Сработал стоп-лосс ({1})"}),
    (r"🔒 عاد السعر إلى سعر الشراء " + N,
     {"en": "🔒 The price returned to the entry price {1}", "fa": "🔒 قیمت به قیمت خرید {1} برگشت",
      "es": "🔒 El precio volvió al precio de compra {1}", "ru": "🔒 Цена вернулась к цене покупки {1}"}),
    (r"🔒 عاد السعر إلى " + LV + " " + N,
     {"en": "🔒 The price returned to {L1} at {2}", "fa": "🔒 قیمت به {L1} {2} برگشت",
      "es": "🔒 El precio volvió al {L1} en {2}", "ru": "🔒 Цена вернулась к {L1} ({2})"}),
    (r"تم إغلاق الكمية المتبقية على " + LV + r" بربح " + N + " ✅",
     {"en": "The rest of the position was closed at {L1} with a profit of {2} ✅",
      "fa": "باقی‌مانده سهم در {L1} با سود {2} بسته شد ✅",
      "es": "El resto de la posición se cerró en el {L1} con una ganancia de {2} ✅",
      "ru": "Остаток позиции закрыт на {L1} с прибылью {2} ✅"}),
    # ---- آخر اليوم ----
    (r"🔔 السوق يغلق خلال 5 دقائق — ننصح بإغلاق الصفقة الآن قبل إغلاق السوق",
     {"en": "🔔 The market closes in 5 minutes — we recommend closing the trade now",
      "fa": "🔔 بازار تا ۵ دقیقه دیگر بسته می‌شود — پیشنهاد می‌کنیم همین حالا معامله را ببندید",
      "es": "🔔 El mercado cierra en 5 minutos — te recomendamos cerrar la operación ahora",
      "ru": "🔔 Рынок закрывается через 5 минут — рекомендуем закрыть сделку сейчас"}),
    (r"🔔 السوق يغلق خلال 5 دقائق — إذا كانت لا تزال معك كمية متبقية، ننصح بإغلاقها الآن قبل إغلاق السوق",
     {"en": "🔔 The market closes in 5 minutes — if you still hold part of the position, we recommend closing it now",
      "fa": "🔔 بازار تا ۵ دقیقه دیگر بسته می‌شود — اگر هنوز بخشی از سهم را دارید، پیشنهاد می‌کنیم همین حالا ببندید",
      "es": "🔔 El mercado cierra en 5 minutos — si aún tienes parte de la posición, te recomendamos cerrarla ahora",
      "ru": "🔔 Рынок закрывается через 5 минут — если у вас ещё есть часть позиции, рекомендуем закрыть её сейчас"}),
    (r"📝 تصحيح: الصفقة لا تزال مفتوحة",
     {"en": "📝 Correction: the trade is still open", "fa": "📝 اصلاح: معامله هنوز باز است",
      "es": "📝 Corrección: la operación sigue abierta", "ru": "📝 Исправление: сделка всё ещё открыта"}),
    (r"📝 تعديل على التوصية: الخروج عند سعر الشراء " + N,
     {"en": "📝 Signal update: exit at the entry price {1}",
      "fa": "📝 اصلاح توصیه: خروج روی قیمت خرید {1}",
      "es": "📝 Actualización de la recomendación: salir en el precio de compra {1}",
      "ru": "📝 Изменение рекомендации: выход по цене покупки {1}"}),
    (r"يبقى وقف الخسارة " + N + r" كما هو، وسنبلغكم عند وصول السعر إلى سعر الشراء",
     {"en": "The stop loss stays at {1}, and we will notify you when the price reaches the entry price",
      "fa": "حد ضرر روی {1} باقی می‌ماند و هنگام رسیدن قیمت به قیمت خرید به شما اطلاع می‌دهیم",
      "es": "El stop loss se mantiene en {1} y le avisaremos cuando el precio llegue al precio de compra",
      "ru": "Стоп-лосс остаётся на {1}, мы сообщим, когда цена дойдёт до цены покупки"}),
    (r"↩️ وصل السعر إلى سعر الشراء " + N + r" — تم إغلاق الصفقة عند سعر الشراء \(([^)]*)\)",
     {"en": "↩️ The price reached the entry price {1} — the trade was closed at the entry price ({2})",
      "fa": "↩️ قیمت به قیمت خرید {1} رسید — معامله روی قیمت خرید بسته شد ({2})",
      "es": "↩️ El precio llegó al precio de compra {1} — la operación se cerró en el precio de compra ({2})",
      "ru": "↩️ Цена дошла до цены покупки {1} — сделка закрыта по цене покупки ({2})"}),
    (r"↩️ ([A-Z.]+) — أُغلقت على سعر الشراء بعد تعديل التوصية \(([^)]*)\)",
     {"en": "↩️ {1} — closed at the entry price after the signal was updated ({2})",
      "fa": "↩️ {1} — پس از اصلاح توصیه روی قیمت خرید بسته شد ({2})",
      "es": "↩️ {1} — cerrada en el precio de compra tras actualizar la recomendación ({2})",
      "ru": "↩️ {1} — закрыта по цене покупки после изменения рекомендации ({2})"}),
    (r"⏸️ تداول السهم متوقف حاليًا — آخر سعر تداول " + N + r"(?: \(([^)]*)\))?",
     {"en": "⏸️ Trading in this stock is currently halted — last traded price {1}{P2}",
      "fa": "⏸️ معاملات این سهم در حال حاضر متوقف است — آخرین قیمت معامله {1}{P2}",
      "es": "⏸️ La cotización de esta acción está suspendida — último precio negociado {1}{P2}",
      "ru": "⏸️ Торги этой акцией сейчас приостановлены — последняя цена сделки {1}{P2}"}),
    (r"ستُحسب نتيجة الصفقة بعد عودة التداول",
     {"en": "The trade result will be counted after trading resumes",
      "fa": "نتیجه معامله پس از ازسرگیری معاملات محاسبه می‌شود",
      "es": "El resultado de la operación se contabilizará cuando se reanude la cotización",
      "ru": "Результат сделки будет посчитан после возобновления торгов"}),
    (r"⏸️ ([A-Z.]+) — تداول السهم متوقف، وستُحسب النتيجة بعد عودة التداول",
     {"en": "⏸️ {1} — trading halted; the result will be counted after trading resumes",
      "fa": "⏸️ {1} — معاملات سهم متوقف است و نتیجه پس از ازسرگیری معاملات محاسبه می‌شود",
      "es": "⏸️ {1} — cotización suspendida; el resultado se contabilizará cuando se reanude",
      "ru": "⏸️ {1} — торги приостановлены; результат будет посчитан после их возобновления"}),
    (r"وستُحسب النتيجة بعد عودة التداول",
     {"en": "and the result will be counted after trading resumes", "fa": "و نتیجه پس از ازسرگیری معاملات محاسبه می‌شود",
      "es": "y el resultado se contabilizará cuando se reanude la cotización", "ru": "и результат будет посчитан после возобновления торгов"}),
    (r"▶️ عاد تداول السهم — تم احتساب إغلاق الكمية المتبقية على سعر " + N + r"(?: \(([^)]*)\))?",
     {"en": "▶️ Trading has resumed — the rest of the position is counted as closed at {1}{P2}",
      "fa": "▶️ معاملات سهم از سر گرفته شد — باقی‌مانده با قیمت {1} بسته‌شده محاسبه شد{P2}",
      "es": "▶️ Se reanudó la cotización — el resto de la posición se contabiliza como cerrado a {1}{P2}",
      "ru": "▶️ Торги возобновлены — остаток позиции считается закрытым по цене {1}{P2}"}),
    (r"▶️ عاد تداول السهم — تم احتساب إغلاق الصفقة على سعر " + N + r"(?: \(([^)]*)\))?",
     {"en": "▶️ Trading has resumed — the trade is counted as closed at {1}{P2}",
      "fa": "▶️ معاملات سهم از سر گرفته شد — معامله با قیمت {1} بسته‌شده محاسبه شد{P2}",
      "es": "▶️ Se reanudó la cotización — la operación se contabiliza como cerrada a {1}{P2}",
      "ru": "▶️ Торги возобновлены — сделка считается закрытой по цене {1}{P2}"}),
    (r"📝 تصحيح النتيجة — تم احتساب إغلاق الكمية المتبقية على سعر " + N + r"(?: \(([^)]*)\))?",
     {"en": "📝 Result correction — the rest of the position is counted as closed at {1}{P2}",
      "fa": "📝 اصلاح نتیجه — باقی‌مانده با قیمت {1} بسته‌شده محاسبه شد{P2}",
      "es": "📝 Corrección del resultado — el resto de la posición se contabiliza como cerrado a {1}{P2}",
      "ru": "📝 Исправление результата — остаток позиции считается закрытым по цене {1}{P2}"}),
    (r"📝 تصحيح النتيجة — تم احتساب إغلاق الصفقة على سعر " + N + r"(?: \(([^)]*)\))?",
     {"en": "📝 Result correction — the trade is counted as closed at {1}{P2}",
      "fa": "📝 اصلاح نتیجه — معامله با قیمت {1} بسته‌شده محاسبه شد{P2}",
      "es": "📝 Corrección del resultado — la operación se contabiliza como cerrada a {1}{P2}",
      "ru": "📝 Исправление результата — сделка считается закрытой по цене {1}{P2}"}),
    (r"\(بدلًا من الرقم السابق الخاطئ\)",
     {"en": "(replacing the previous incorrect figure)", "fa": "(به جای رقم نادرست قبلی)",
      "es": "(en lugar de la cifra incorrecta anterior)", "ru": "(вместо прежней неверной цифры)"}),
    (r"✅ تم احتساب إغلاق الكمية المتبقية على آخر سعر " + N + r"(?: \(([^)]*)\))?",
     {"en": "✅ The rest of the position is counted as closed at the last price {1}{P2}",
      "fa": "✅ باقی‌مانده سهم با آخرین قیمت {1} بسته‌شده محاسبه شد{P2}",
      "es": "✅ El resto de la posición se contabiliza como cerrado al último precio {1}{P2}",
      "ru": "✅ Остаток позиции считается закрытым по последней цене {1}{P2}"}),
    (r"✅ تم احتساب إغلاق الصفقة على آخر سعر " + N + r"(?: \(([^)]*)\))?",
     {"en": "✅ The trade is counted as closed at the last price {1}{P2}",
      "fa": "✅ معامله با آخرین قیمت {1} بسته‌شده محاسبه شد{P2}",
      "es": "✅ La operación se contabiliza como cerrada al último precio {1}{P2}",
      "ru": "✅ Сделка считается закрытой по последней цене {1}{P2}"}),
    (r"آخر سعر " + N + r"(?: \(([^)]*)\))?",
     {"en": "Last price {1}{P2}", "fa": "آخرین قیمت {1}{P2}", "es": "Último precio {1}{P2}", "ru": "Последняя цена {1}{P2}"}),
    (r"🔔 تم إغلاق الكمية المتبقية على سعر إغلاق السوق " + N + r"(?: \(([^)]*)\))?",
     {"en": "🔔 The rest of the position was closed at the market close price {1}{P2}",
      "fa": "🔔 باقی‌مانده سهم با قیمت پایانی بازار {1} بسته شد{P2}",
      "es": "🔔 El resto de la posición se cerró al precio de cierre del mercado {1}{P2}",
      "ru": "🔔 Остаток позиции закрыт по цене закрытия рынка {1}{P2}"}),
    (r"🔔 تم إغلاق الصفقة على سعر إغلاق السوق " + N + r"(?: \(([^)]*)\))?",
     {"en": "🔔 The trade was closed at the market close price {1}{P2}",
      "fa": "🔔 معامله با قیمت پایانی بازار {1} بسته شد{P2}",
      "es": "🔔 La operación se cerró al precio de cierre del mercado {1}{P2}",
      "ru": "🔔 Сделка закрыта по цене закрытия рынка {1}{P2}"}),
    (r"\(النتيجة المحتسبة: " + LV + r" ✅\)",
     {"en": "(Counted result: {L1} ✅)", "fa": "(نتیجه محاسبه‌شده: {L1} ✅)", "es": "(Resultado registrado: {L1} ✅)",
      "ru": "(Засчитанный результат: {L1} ✅)"}),
    # ---- عبارات ثابتة في رسالة التوصية ----
    (r"🔷 السهم:", {"en": "🔷 Stock:", "fa": "🔷 سهم:", "es": "🔷 Acción:", "ru": "🔷 Акция:"}),
    (r"💰 سعر الشراء:", {"en": "💰 Entry price:", "fa": "💰 قیمت خرید:", "es": "💰 Precio de compra:", "ru": "💰 Цена покупки:"}),
    (r"🎯 الهدف الأول:", {"en": "🎯 Target 1:", "fa": "🎯 هدف اول:", "es": "🎯 Objetivo 1:", "ru": "🎯 Цель 1:"}),
    (r"🎯 الهدف الثاني:", {"en": "🎯 Target 2:", "fa": "🎯 هدف دوم:", "es": "🎯 Objetivo 2:", "ru": "🎯 Цель 2:"}),
    (r"🎯 الهدف الثالث:", {"en": "🎯 Target 3:", "fa": "🎯 هدف سوم:", "es": "🎯 Objetivo 3:", "ru": "🎯 Цель 3:"}),
    (r"🎯 الهدف الرابع:", {"en": "🎯 Target 4:", "fa": "🎯 هدف چهارم:", "es": "🎯 Objetivo 4:", "ru": "🎯 Цель 4:"}),
    (r"⛔ وقف الخسارة:", {"en": "⛔ Stop loss:", "fa": "⛔ حد ضرر:", "es": "⛔ Stop loss:", "ru": "⛔ Стоп-лосс:"}),
    (r"📌 طريقة الخروج:", {"en": "📌 Exit plan:", "fa": "📌 روش خروج:", "es": "📌 Plan de salida:", "ru": "📌 План выхода:"}),
    (r"عند كل هدف بِع جزءًا من الكمية:",
     {"en": "At each target, sell part of your position:", "fa": "در هر هدف، بخشی از سهم را بفروشید:",
      "es": "En cada objetivo, vende parte de la posición:", "ru": "На каждой цели продавайте часть позиции:"}),
    (r"• بعد الهدف الأول ← الوقف يبقى كما هو",
     {"en": "• After Target 1 → keep the stop where it is", "fa": "• بعد از هدف اول ← حد ضرر را تغییر ندهید",
      "es": "• Tras el objetivo 1 → mantén el stop donde está", "ru": "• После цели 1 → стоп оставьте на месте"}),
    (r"• بعد الهدف الأول ← الوقف على سعر الشراء",
     {"en": "• After Target 1 → move the stop to the entry price", "fa": "• بعد از هدف اول ← حد ضرر روی قیمت خرید",
      "es": "• Tras el objetivo 1 → sube el stop al precio de compra", "ru": "• После цели 1 → стоп на цену покупки"}),
    (r"• بعد الهدف الثاني ← الوقف على الهدف الأول",
     {"en": "• After Target 2 → move the stop to Target 1", "fa": "• بعد از هدف دوم ← حد ضرر روی هدف اول",
      "es": "• Tras el objetivo 2 → sube el stop al objetivo 1", "ru": "• После цели 2 → стоп на цель 1"}),
    (r"• بعد الهدف الثالث ← الوقف على الهدف الثاني",
     {"en": "• After Target 3 → move the stop to Target 2", "fa": "• بعد از هدف سوم ← حد ضرر روی هدف دوم",
      "es": "• Tras el objetivo 3 → sube el stop al objetivo 2", "ru": "• После цели 3 → стоп на цель 2"}),
    (r"أو بِع الكمية كلها عند الهدف الأول",
     {"en": "Or sell the whole position at Target 1", "fa": "یا کل سهم را در هدف اول بفروشید",
      "es": "O vende toda la posición en el objetivo 1", "ru": "Или продайте всю позицию на цели 1"}),
    (r"الصفقة مستمرة حتى تحقيق الأهداف أو الوقف، حتى لو امتدت لأكثر من يوم",
     {"en": "The trade stays open until a target or the stop is hit, even if it takes more than a day",
      "fa": "معامله تا رسیدن به اهداف یا حد ضرر باز می‌ماند، حتی اگر بیش از یک روز طول بکشد",
      "es": "La operación sigue abierta hasta alcanzar los objetivos o el stop, aunque dure más de un día",
      "ru": "Сделка остаётся открытой до достижения целей или стопа, даже если это займёт больше дня"}),
    (r"🚨 التزم بوقف الخسارة بدقة، ولا تحتفظ بالسهم لليوم التالي",
     {"en": "🚨 Stick strictly to the stop loss and do not hold the stock overnight",
      "fa": "🚨 دقیقاً به حد ضرر پایبند باشید و سهم را برای روز بعد نگه ندارید",
      "es": "🚨 Respeta estrictamente el stop loss y no mantengas la acción hasta el día siguiente",
      "ru": "🚨 Строго соблюдайте стоп-лосс и не держите акцию до следующего дня"}),
    (r"⭐👑 شراء مستثمرين رئيسيين — إشارة الصفوة",
     {"en": "⭐👑 Insider buying — Al-Safwa signal", "fa": "⭐👑 خرید سهامداران عمده — سیگنال الصفوه",
      "es": "⭐👑 Compras de accionistas principales — señal Al-Safwa", "ru": "⭐👑 Покупки крупных акционеров — сигнал Al-Safwa"}),
    (r"📌 شراء حديث وبحجم كبير مقارنة بتداول السهم",
     {"en": "📌 Recent, large buying compared with the stock's trading volume",
      "fa": "📌 خرید اخیر و با حجم زیاد نسبت به معاملات سهم",
      "es": "📌 Compras recientes y de gran tamaño en comparación con el volumen de la acción",
      "ru": "📌 Недавние крупные покупки по сравнению с объёмом торгов акцией"}),
    (r"⭐ شراء مستثمرين رئيسيين في السهم خلال آخر 30 يوم",
     {"en": "⭐ Insider buying in this stock in the last 30 days",
      "fa": "⭐ خرید سهامداران عمده در این سهم طی ۳۰ روز گذشته",
      "es": "⭐ Compras de accionistas principales en esta acción en los últimos 30 días",
      "ru": "⭐ Покупки крупных акционеров в этой акции за последние 30 дней"}),
]
_COMPILED = [(re.compile(p), t) for p, t in RULES]


# أكواد اللهجات العربية (ISO 639-3) — بتتعامل زي ar بالظبط
AR_DIALECTS = ("ars", "arz", "acm", "afb", "apc", "ajp", "acw", "acq", "ayl", "aeb", "ary", "arq", "ayn")


def lang_of(code):
    """كود لغة تيليجرام ← لغة الرسالة. None = عربي."""
    c = (code or "").split("-")[0].lower()
    if c == "ar" or c in AR_DIALECTS:
        return None
    return c if c in LANGS else "en"          # لغة مش معروفة أو أي لغة تانية ← إنجليزي


def _fill(tmpl, m, lang):
    out = tmpl
    for i, g in enumerate(m.groups(), 1):
        g = g or ""
        out = out.replace(f"{{L{i}}}", LEVELS.get(g, {}).get(lang, g))
        out = out.replace(f"{{R{i}}}", RISK.get(g, {}).get(lang, g))
        out = out.replace(f"{{P{i}}}", f" ({g})" if g else "")
        out = out.replace(f"{{{i}}}", g)
    return out


def localize_raw(text, lang, p0="", p1=""):
    """قواعد التوصيات بس (من غير التأكد)، وكل جزء اتترجم بيتحط بين p0 و p1."""
    out = text
    for rx, t in _COMPILED:
        if lang in t:
            out = rx.sub(lambda m: p0 + _fill(t[lang], m, lang) + p1, out)
    return out


def localize(text, code):
    """الرسالة بلغة العميل، أو العربي زي ما هو لو اللغة عربي أو لو الترجمة ما غطتش الرسالة كلها."""
    lang = lang_of(code)
    if not lang or not text:
        return text
    out = text
    for rx, t in _COMPILED:
        if lang in t:
            out = rx.sub(lambda m: _fill(t[lang], m, lang), out)
    if lang != "fa" and _AR.search(out):
        LOG.warning("translation incomplete (%s): %s", lang, out[:120].replace("\n", " | "))
        return text
    if lang == "fa":
        # الفارسي بيستخدم حروف عربية؛ بنتأكد إن مفيش جملة عربية فضلت زي ما هي
        for ar in ("الهدف", "سعر الشراء", "وقف الخسارة", "تحقق", "الكمية", "الصفقة", "التوصية", "إغلاق"):
            if ar in out:
                LOG.warning("translation incomplete (fa): %s", out[:120].replace("\n", " | "))
                return text
    return out
