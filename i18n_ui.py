# -*- coding: utf-8 -*-
"""
ترجمة واجهة بوت الصفوة (كل رسايل البوت للعميل + الأزرار + قايمة الأوامر) بلغة تطبيق تيليجرام بتاعه.

  عربي                         ← عربي زي ما هي
  فارسي / إسباني / روسي        ← بلغته
  أي لغة تانية أو مش معروفة     ← إنجليزي
الإدارة دايمًا بالعربي.

الترجمة بتحصل وقت الإرسال (telegram_api) فالكود نفسه ما اتغيرش:
  ١) جمل كاملة فيها أرقام أو تواريخ (أنماط)
  ٢) جمل التوصيات نفسها (i18n_signals)
  ٣) العبارات الثابتة (الأطول الأول)
لو فضل كلام عربي ما اترجمش، الرسالة بتتبعت بالعربي زي ما هي ونكتب في اللوج، علشان العميل ما يستلمش رسالة
نصها مترجم ونصها لأ.
"""
import re
I18N_VERSION = '2027-01-01 (تجربة أسبوع + التذبذب)'
import time
import logging

import i18n_signals as SIG

LOG = logging.getLogger(__name__)
LANGS = ("en", "fa", "es", "ru")
P0, P1 = "\x01", "\x02"                 # حدود الجزء اللي اتترجم (ما يتترجمش تاني)
X0, X1 = "\x03", "\x04"                 # كلام بيعدّي زي ما هو (رسالة الإدارة للعميل)


def T(en, fa, es, ru):
    return {"en": en, "fa": fa.replace("ي", "ی").replace("ك", "ک"), "es": es, "ru": ru}


MONTHS = {
    "يناير": T("January", "ژانویه", "enero", "января"), "فبراير": T("February", "فوریه", "febrero", "февраля"),
    "مارس": T("March", "مارس", "marzo", "марта"), "أبريل": T("April", "آوریل", "abril", "апреля"),
    "مايو": T("May", "مه", "mayo", "мая"), "يونيو": T("June", "ژوئن", "junio", "июня"),
    "يوليو": T("July", "ژوئیه", "julio", "июля"), "أغسطس": T("August", "اوت", "agosto", "августа"),
    "سبتمبر": T("September", "سپتامبر", "septiembre", "сентября"), "أكتوبر": T("October", "اکتبر", "octubre", "октября"),
    "نوفمبر": T("November", "نوامبر", "noviembre", "ноября"), "ديسمبر": T("December", "دسامبر", "diciembre", "декабря"),
}
MONTHS_NOM = {"ru": {"января": "Январь", "февраля": "Февраль", "марта": "Март", "апреля": "Апрель", "мая": "Май",
                     "июня": "Июнь", "июля": "Июль", "августа": "Август", "сентября": "Сентябрь", "октября": "Октябрь",
                     "ноября": "Ноябрь", "декабря": "Декабрь"}}
DAYS = {
    "الاثنين": T("Monday", "دوشنبه", "lunes", "понедельник"), "الثلاثاء": T("Tuesday", "سه‌شنبه", "martes", "вторник"),
    "الأربعاء": T("Wednesday", "چهارشنبه", "miércoles", "среда"), "الخميس": T("Thursday", "پنجشنبه", "jueves", "четверг"),
    "الجمعة": T("Friday", "جمعه", "viernes", "пятница"), "السبت": T("Saturday", "شنبه", "sábado", "суббота"),
    "الأحد": T("Sunday", "یکشنبه", "domingo", "воскресенье"),
}

# ---------- ١) جمل فيها أرقام / تواريخ ----------
# {n} = الجزء رقم n زي ما هو، {Tn} = الجزء رقم n بعد ترجمته، {Xn} = الجزء رقم n يعدّي من غير ترجمة
PATTERNS = [
    (r"📩 رسالة من فريق الصفوة:\n(.*)",
     T("📩 Message from the Al-Safwa team:\n{X1}", "📩 پیام از تیم الصفوه:\n{X1}",
       "📩 Mensaje del equipo de Al-Safwa:\n{X1}", "📩 Сообщение от команды Al-Safwa:\n{X1}")),
    # الاشتراك والرصيد
    (r"🎁 استخدم البرومو كود (\S+) لخصم (\S+) على الاشتراك الشهري\.",
     T("🎁 Use promo code {1} to get {2} off the monthly subscription.",
       "🎁 با کد تخفیف {1}، {2} تخفیف روی اشتراک ماهانه بگیرید.",
       "🎁 Usa el código promocional {1} para obtener un {2} de descuento en la suscripción mensual.",
       "🎁 Используйте промокод {1}, чтобы получить скидку {2} на месячную подписку.")),
    (r"🎁 استخدم البرومو كود (\S+) للحصول على خصم على الاشتراك الشهري\.",
     T("🎁 Use promo code {1} to get a discount on the monthly subscription.",
       "🎁 با کد تخفیف {1} روی اشتراک ماهانه تخفیف بگیرید.",
       "🎁 Usa el código promocional {1} para obtener un descuento en la suscripción mensual.",
       "🎁 Используйте промокод {1}, чтобы получить скидку на месячную подписку.")),
    (r"💳 باقة (\d+) توصيات — (\S+) دولار",
     T("💳 {1}-signal package — {2} USD", "💳 بسته {1} توصیه — {2} دلار", "💳 Paquete de {1} señales — {2} USD",
       "💳 Пакет из {1} сигналов — {2} USD")),
    (r"💳 باقة (\d+) توصيات",
     T("💳 {1}-signal package", "💳 بسته {1} توصیه", "💳 Paquete de {1} señales", "💳 Пакет из {1} сигналов")),
    (r"📅 الاشتراك الشهري ساري حتى (.+?) \(متبقٍ (.+?)\)",
     T("📅 Monthly subscription valid until {T1} ({T2} left)", "📅 اشتراک ماهانه تا {T1} معتبر است ({T2} باقی‌مانده)",
       "📅 Suscripción mensual válida hasta el {T1} (quedan {T2})", "📅 Месячная подписка действует до {T1} (осталось {T2})")),
    (r"أهلًا بك في الصفوة 👑\n🎁 تم تفعيل تجربتك المجانية لمدة أسبوع، وستصلك مجموعة من توصياتنا اليومية هنا\.",
     T("Welcome to Al-Safwa 👑\n🎁 Your one-week free trial is active, and you will receive a share of our daily signals here.",
       "به الصفوه خوش آمدید 👑\n🎁 دوره آزمایشی رایگان یک‌هفته‌ای شما فعال شد و بخشی از توصیه‌های روزانه ما همین‌جا برای شما ارسال می‌شود.",
       "Bienvenido a Al-Safwa 👑\n🎁 Tu prueba gratuita de una semana está activa y recibirás aquí una parte de nuestras señales diarias.",
       "Добро пожаловать в Al-Safwa 👑\n🎁 Ваш недельный бесплатный пробный период активирован, и здесь вы будете получать часть наших ежедневных сигналов.")),
    (r"أهلًا بك في الصفوة 👑\n🎁 تم تفعيل تجربتك المجانية لمدة ([\d.]+) أيام، وستصلك مجموعة من توصياتنا اليومية هنا\.",
     T("Welcome to Al-Safwa 👑\n🎁 Your {1}-day free trial is active, and you will receive a share of our daily signals here.",
       "به الصفوه خوش آمدید 👑\n🎁 دوره آزمایشی رایگان {1} روزه شما فعال شد و بخشی از توصیه‌های روزانه ما همین‌جا برای شما ارسال می‌شود.",
       "Bienvenido a Al-Safwa 👑\n🎁 Tu prueba gratuita de {1} días está activa y recibirás aquí una parte de nuestras señales diarias.",
       "Добро пожаловать в Al-Safwa 👑\n🎁 Ваш бесплатный пробный период на {1} дн. активирован, и здесь вы будете получать часть наших ежедневных сигналов.")),
    (r"🎉 تم تفعيل تجربتك المجانية لمدة (?:أسبوع|[\d.]+ أيام)، وستصلك مجموعة من توصياتنا اليومية هنا\.",
     T("🎉 Your free trial is active, and you will receive a share of our daily signals here.",
       "🎉 دوره آزمایشی رایگان شما فعال شد و بخشی از توصیه‌های روزانه ما همین‌جا برای شما ارسال می‌شود.",
       "🎉 Tu prueba gratuita está activa y recibirás aquí una parte de nuestras señales diarias.",
       "🎉 Ваш бесплатный пробный период активирован, и здесь вы будете получать часть наших ежедневных сигналов.")),
    (r"📅 تبدأ: (الاثنين|الثلاثاء|الأربعاء|الخميس|الجمعة|السبت|الأحد) (.+?) \(قبل افتتاح السوق الأمريكي\)",
     T("📅 Starts: {D1} {T2} (before the US market opens)", "📅 شروع: {D1} {T2} (پیش از بازگشایی بازار آمریکا)",
       "📅 Empieza: {D1} {T2} (antes de la apertura del mercado de EE. UU.)", "📅 Начало: {D1} {T2} (до открытия рынка США)")),
    (r"(?m)📅 تبدأ: (الاثنين|الثلاثاء|الأربعاء|الخميس|الجمعة|السبت|الأحد) (.+?)$",
     T("📅 Starts: {D1} {T2}", "📅 شروع: {D1} {T2}", "📅 Empieza: {D1} {T2}", "📅 Начало: {D1} {T2}")),
    (r"(?m)📅 تنتهي: (الاثنين|الثلاثاء|الأربعاء|الخميس|الجمعة|السبت|الأحد) (.+?)$",
     T("📅 Ends: {D1} {T2}", "📅 پایان: {D1} {T2}", "📅 Termina: {D1} {T2}", "📅 Окончание: {D1} {T2}")),
    (r"⏳ ستصلك أول توصية يوم (الاثنين|الثلاثاء|الأربعاء|الخميس|الجمعة|السبت|الأحد) (.+?) مع توصيات ما قبل افتتاح السوق الأمريكي\.",
     T("⏳ Your first signal will arrive on {D1} {T2} with the pre-market signals of the US market.",
       "⏳ اولین توصیه شما روز {D1} {T2} همراه با توصیه‌های پیش از بازگشایی بازار آمریکا می‌رسد.",
       "⏳ Tu primera señal llegará el {D1} {T2} con las señales previas a la apertura del mercado de EE. UU.",
       "⏳ Ваш первый сигнал придёт в {D1} {T2} вместе с сигналами до открытия рынка США.")),
    (r"(?m)^ستصلك التوصيات الجديدة هنا فور صدورها\.$",
     T("New signals will arrive here as soon as they are issued.", "توصیه‌های جدید به محض انتشار همین‌جا ارسال می‌شود.",
       "Las nuevas señales llegarán aquí en cuanto se publiquen.", "Новые сигналы будут приходить сюда сразу после публикации.")),
    (r"وبعد انتهاء التجربة يمكنك الاشتراك من «💳 اشترك الآن»\.",
     T("When the trial ends, you can subscribe from “💳 Subscribe now”.", "پس از پایان دوره آزمایشی می‌توانید از «💳 اکنون مشترک شوید» اشتراک بگیرید.",
       "Cuando termine la prueba, puedes suscribirte desde «💳 Suscríbete ahora».", "После окончания пробного периода вы можете оформить подписку через «💳 Подписаться».")),
    (r"🎉 كل عام وأنت بخير!",
     T("🎉 Happy New Year!", "🎉 سال نو مبارک!", "🎉 ¡Feliz Año Nuevo!", "🎉 С Новым годом!")),
    (r"بمناسبة العام الجديد 2027، أضفنا إلى اشتراكك أسبوعًا مجانيًا 🎁",
     T("To celebrate the new year 2027, we have added a free week to your subscription 🎁",
       "به مناسبت سال نو ۲۰۲۷، یک هفته رایگان به اشتراک شما اضافه کردیم 🎁",
       "Para celebrar el año nuevo 2027, hemos añadido una semana gratis a tu suscripción 🎁",
       "В честь Нового 2027 года мы добавили к вашей подписке бесплатную неделю 🎁")),
    (r"بمناسبة العام الجديد 2027، أهديناك أسبوعًا مجانيًا من توصيات بوت الصفوة 🎁",
     T("To celebrate the new year 2027, we are giving you a free week of Al-Safwa Bot signals 🎁",
       "به مناسبت سال نو ۲۰۲۷، یک هفته رایگان از توصیه‌های ربات الصفوه به شما هدیه دادیم 🎁",
       "Para celebrar el año nuevo 2027, te regalamos una semana gratis de señales de Al-Safwa Bot 🎁",
       "В честь Нового 2027 года дарим вам бесплатную неделю сигналов бота Al-Safwa 🎁")),
    (r"📅 اشتراكك الآن ساري حتى (الاثنين|الثلاثاء|الأربعاء|الخميس|الجمعة|السبت|الأحد) (.+?)\.",
     T("📅 Your subscription is now valid until {D1} {T2}.", "📅 اشتراک شما اکنون تا {D1} {T2} معتبر است.",
       "📅 Tu suscripción ahora es válida hasta el {D1} {T2}.", "📅 Ваша подписка теперь действует до {D1} {T2}.")),
    (r"📅 أصبحت تجربتك المجانية سارية حتى (الاثنين|الثلاثاء|الأربعاء|الخميس|الجمعة|السبت|الأحد) (.+?)\.",
     T("📅 Your free trial is now valid until {D1} {T2}.", "📅 دوره آزمایشی رایگان شما اکنون تا {D1} {T2} معتبر است.",
       "📅 Tu prueba gratuita ahora es válida hasta el {D1} {T2}.", "📅 Ваш бесплатный пробный период теперь действует до {D1} {T2}.")),
    (r"⏰ تبدأ توصياتك مع أول توصيات قبل افتتاح السوق الأمريكي، ومن هناك تبدأ مدة التجربة\.",
     T("⏰ Your signals start with the first pre-market signals of the US market, and your trial period starts from there.",
       "⏰ توصیه‌های شما با اولین توصیه‌های پیش از بازگشایی بازار آمریکا شروع می‌شود و مدت دوره آزمایشی از همان زمان آغاز می‌شود.",
       "⏰ Tus señales empiezan con las primeras señales previas a la apertura del mercado de EE. UU., y tu periodo de prueba empieza desde ahí.",
       "⏰ Ваши сигналы начнутся с первых сигналов до открытия рынка США, и с этого момента начнётся пробный период.")),
    (r"🎁 التجربة المجانية سارية حتى (.+?) \(متبقٍ (.+?)\)",
     T("🎁 Free trial valid until {T1} ({T2} left)", "🎁 دوره آزمایشی رایگان تا {T1} معتبر است ({T2} باقی‌مانده)",
       "🎁 Prueba gratuita válida hasta el {T1} (quedan {T2})", "🎁 Бесплатный пробный период действует до {T1} (осталось {T2})")),
    (r"أهلًا بك في الصفوة 👑\n🎁 تم تفعيل تجربتك المجانية تلقائيًا لمدة أسبوع: ستصلك مجموعة من توصياتنا اليومية هنا فور صدورها\.",
     T("Welcome to Al-Safwa 👑\n🎁 Your one-week free trial has been activated automatically: you will receive a share of our daily signals here as soon as they are issued.",
       "به الصفوه خوش آمدید 👑\n🎁 دوره آزمایشی رایگان یک‌هفته‌ای شما به طور خودکار فعال شد: بخشی از توصیه‌های روزانه ما به محض انتشار همین‌جا برای شما ارسال می‌شود.",
       "Bienvenido a Al-Safwa 👑\n🎁 Tu prueba gratuita de una semana se activó automáticamente: recibirás una parte de nuestras señales diarias aquí en cuanto se publiquen.",
       "Добро пожаловать в Al-Safwa 👑\n🎁 Ваш недельный бесплатный пробный период активирован автоматически: часть наших ежедневных сигналов будет приходить сюда сразу после публикации.")),
    (r"أهلًا بك في الصفوة 👑\n🎁 تم تفعيل تجربتك المجانية تلقائيًا لمدة ([\d.]+) أيام: ستصلك مجموعة من توصياتنا اليومية هنا فور صدورها\.",
     T("Welcome to Al-Safwa 👑\n🎁 Your {1}-day free trial has been activated automatically: you will receive a share of our daily signals here as soon as they are issued.",
       "به الصفوه خوش آمدید 👑\n🎁 دوره آزمایشی رایگان {1} روزه شما به طور خودکار فعال شد: بخشی از توصیه‌های روزانه ما به محض انتشار همین‌جا برای شما ارسال می‌شود.",
       "Bienvenido a Al-Safwa 👑\n🎁 Tu prueba gratuita de {1} días se activó automáticamente: recibirás una parte de nuestras señales diarias aquí en cuanto se publiquen.",
       "Добро пожаловать в Al-Safwa 👑\n🎁 Ваш бесплатный пробный период на {1} дн. активирован автоматически: часть наших ежедневных сигналов будет приходить сюда сразу после публикации.")),
    (r"🎉 تم تفعيل التجربة المجانية لمدة (أسبوع|[\d.]+ أيام): ستصلك مجموعة من توصياتنا اليومية\.\nستصلك التوصيات الجديدة هنا فور صدورها\.\nوبعد انتهاء التجربة يمكنك الاشتراك من «💳 اشترك الآن»\.",
     T("🎉 Your free trial is active: you will receive a share of our daily signals.\nNew signals will arrive here as soon as they are issued.\nWhen the trial ends, you can subscribe from “💳 Subscribe now”.",
       "🎉 دوره آزمایشی رایگان فعال شد: بخشی از توصیه‌های روزانه ما را دریافت می‌کنید.\nتوصیه‌های جدید به محض انتشار همین‌جا ارسال می‌شود.\nپس از پایان دوره آزمایشی می‌توانید از «💳 اکنون مشترک شوید» اشتراک بگیرید.",
       "🎉 Tu prueba gratuita está activa: recibirás una parte de nuestras señales diarias.\nLas nuevas señales llegarán aquí en cuanto se publiquen.\nCuando termine la prueba, puedes suscribirte desde «💳 Suscríbete ahora».",
       "🎉 Пробный период активирован: вы будете получать часть наших ежедневных сигналов.\nНовые сигналы будут приходить сюда сразу после публикации.\nПосле окончания пробного периода вы можете оформить подписку через «💳 Подписаться».")),
    (r"🎁 هدية من بوت الصفوة: لاحظنا أن نتائج التوصيات خلال تجربتك المجانية لم تكن بالمستوى الذي نطمح إليه، لذلك أعدنا فتح تجربتك المجانية حتى (.+?)\.\nستصلك التوصيات الجديدة هنا فور صدورها\.",
     T("🎁 A gift from Al-Safwa Bot: we noticed the signal results during your free trial were not at the level we aim for, so we have reopened your free trial until {T1}.\nYou will receive new signals here as soon as they are issued.",
       "🎁 هدیه‌ای از ربات الصفوه: متوجه شدیم نتایج توصیه‌ها در دوره آزمایشی رایگان شما در سطح مورد انتظار ما نبود، به همین دلیل دوره آزمایشی شما را تا {T1} دوباره باز کردیم.\nتوصیه‌های جدید به محض انتشار همین‌جا برای شما ارسال می‌شود.",
       "🎁 Un regalo de Al-Safwa Bot: notamos que los resultados de las recomendaciones durante tu prueba gratuita no estuvieron al nivel que buscamos, así que hemos reabierto tu prueba gratuita hasta el {T1}.\nRecibirás las nuevas recomendaciones aquí en cuanto se publiquen.",
       "🎁 Подарок от бота Al-Safwa: мы заметили, что результаты рекомендаций в вашем пробном периоде были ниже нашего уровня, поэтому мы снова открыли ваш бесплатный пробный период до {T1}.\nНовые рекомендации будут приходить сюда сразу после выхода.")),
    (r"💳 رصيدك: (.+)",
     T("💳 Your balance: {T1}", "💳 اعتبار شما: {T1}", "💳 Tu saldo: {T1}", "💳 Ваш баланс: {T1}")),
    (r"✅ رصيدك في الصفوة الآن: (.+)",
     T("✅ Your Al-Safwa balance is now: {T1}", "✅ اعتبار شما در الصفوه اکنون: {T1}", "✅ Tu saldo en Al-Safwa ahora: {T1}",
       "✅ Ваш баланс в Al-Safwa теперь: {T1}")),
    (r"🎁 التجربة المجانية: (\d+) من (\d+) توصيات ناجحة",
     T("🎁 Free trial: {1} of {2} successful signals", "🎁 دوره آزمایشی رایگان: {1} از {2} توصیه موفق",
       "🎁 Prueba gratuita: {1} de {2} señales exitosas", "🎁 Бесплатный пробный период: {1} из {2} успешных сигналов")),
    (r"⏰ اشتراكك الشهري في الصفوة ينتهي في (.+?)\.\nللاستمرار دون انقطاع اضغط «اشترك الآن» وجدّد اشتراكك\.",
     T("⏰ Your Al-Safwa monthly subscription ends on {T1}.\nTo continue without interruption, tap “Subscribe now” and renew.",
       "⏰ اشتراک ماهانه شما در الصفوه در تاریخ {T1} تمام می‌شود.\nبرای ادامه بدون وقفه، «اکنون مشترک شوید» را بزنید و اشتراک را تمدید کنید.",
       "⏰ Tu suscripción mensual a Al-Safwa termina el {T1}.\nPara continuar sin interrupciones, pulsa «Suscríbete ahora» y renueva.",
       "⏰ Ваша месячная подписка на Al-Safwa заканчивается {T1}.\nЧтобы продолжить без перерыва, нажмите «Подписаться» и продлите подписку.")),
    (r"✅ تم تفعيل اشتراكك الشهري في الصفوة حتى (.+?)\.\nستصلك التوصيات الجديدة هنا فور صدورها 👑",
     T("✅ Your Al-Safwa monthly subscription is active until {T1}.\nYou will receive new signals here as soon as they are issued 👑",
       "✅ اشتراک ماهانه شما در الصفوه تا {T1} فعال شد.\nتوصیه‌های جدید به محض انتشار همین‌جا برای شما ارسال می‌شود 👑",
       "✅ Tu suscripción mensual a Al-Safwa está activa hasta el {T1}.\nRecibirás las nuevas señales aquí en cuanto se publiquen 👑",
       "✅ Ваша месячная подписка на Al-Safwa активна до {T1}.\nНовые сигналы будут приходить сюда сразу после публикации 👑")),
    (r"✅ تم تسجيل اشتراكك في الصفوة من (.+?) حتى (.+?)\.\nستصلك التوصيات الجديدة هنا بداية من (.+?) 👑",
     T("✅ Your Al-Safwa subscription is registered from {T1} to {T2}.\nYou will receive new signals here starting {T3} 👑",
       "✅ اشتراک شما در الصفوه از {T1} تا {T2} ثبت شد.\nتوصیه‌های جدید از {T3} همین‌جا برای شما ارسال می‌شود 👑",
       "✅ Tu suscripción a Al-Safwa quedó registrada del {T1} al {T2}.\nRecibirás las nuevas señales aquí a partir del {T3} 👑",
       "✅ Ваша подписка на Al-Safwa оформлена с {T1} по {T2}.\nНовые сигналы будут приходить сюда начиная с {T3} 👑")),
    (r"🎁 هدية من بوت الصفوة: لاحظنا أن نتائج التوصيات خلال تجربتك المجانية لم تكن بالمستوى الذي نطمح إليه، لذلك أعدنا فتح تجربتك المجانية\.\nستصلك التوصيات الجديدة هنا فور صدورها حتى يصل إجمالي عائد توصياتك إلى ([\d.]+)%\.",
     T("🎁 A gift from Al-Safwa Bot: we noticed the signal results during your free trial were not at the level we aim for, so we have reopened your free trial.\nYou will receive new signals here as soon as they are issued until the total return of your signals reaches {1}%.",
       "🎁 هدیه‌ای از ربات الصفوه: متوجه شدیم نتایج توصیه‌ها در دوره آزمایشی رایگان شما در سطح مورد انتظار ما نبود، به همین دلیل دوره آزمایشی شما را دوباره باز کردیم.\nتوصیه‌های جدید به محض انتشار همین‌جا برای شما ارسال می‌شود تا مجموع بازده توصیه‌های شما به {1}% برسد.",
       "🎁 Un regalo de Al-Safwa Bot: notamos que los resultados de las recomendaciones durante tu prueba gratuita no estuvieron al nivel que buscamos, así que hemos reabierto tu prueba gratuita.\nRecibirás las nuevas recomendaciones aquí en cuanto se publiquen hasta que la rentabilidad total de tus recomendaciones llegue al {1}%.",
       "🎁 Подарок от бота Al-Safwa: мы заметили, что результаты рекомендаций в вашем пробном периоде были ниже нашего уровня, поэтому мы снова открыли ваш бесплатный пробный период.\nНовые рекомендации будут приходить сюда сразу после выхода, пока общая доходность ваших рекомендаций не достигнет {1}%.")),
    (r"🎁 التجربة المجانية مستمرة حتى يصل إجمالي العائد إلى ([\d.]+)% \(الآن ([+\-\d.]+)%\)",
     T("🎁 Your free trial continues until the total return reaches {1}% (now {2}%)",
       "🎁 دوره آزمایشی رایگان ادامه دارد تا مجموع بازده به {1}% برسد (اکنون {2}%)",
       "🎁 Tu prueba gratuita continúa hasta que la rentabilidad total llegue al {1}% (ahora {2}%)",
       "🎁 Бесплатный пробный период продолжается, пока общая доходность не достигнет {1}% (сейчас {2}%)")),
    (r"🎁 التجربة المجانية مستمرة حتى يصل إجمالي العائد إلى ([\d.]+)%",
     T("🎁 Your free trial continues until the total return reaches {1}%",
       "🎁 دوره آزمایشی رایگان ادامه دارد تا مجموع بازده به {1}% برسد",
       "🎁 Tu prueba gratuita continúa hasta que la rentabilidad total llegue al {1}%",
       "🎁 Бесплатный пробный период продолжается, пока общая доходность не достигнет {1}%")),
    (r"✅ تم تمديد اشتراكك في الصفوة أسبوعًا حتى (.+?)\.\nستصلك التوصيات الجديدة هنا فور صدورها 👑",
     T("✅ Your Al-Safwa subscription was extended by one week until {T1}.\nYou will receive new signals here as soon as they are issued 👑",
       "✅ اشتراک شما در الصفوه یک هفته تا {T1} تمدید شد.\nتوصیه‌های جدید به محض انتشار همین‌جا ارسال می‌شود 👑",
       "✅ Tu suscripción a Al-Safwa se extendió una semana hasta el {T1}.\nRecibirás las nuevas señales aquí en cuanto se publiquen 👑",
       "✅ Ваша подписка Al-Safwa продлена на неделю до {T1}.\nНовые сигналы будут приходить сюда сразу после публикации 👑")),
    (r"✅ تم استلام الدفع بنجاح، وتم تمديد اشتراكك أسبوعًا حتى (.+?)\.\nستصلك التوصيات الجديدة فور صدورها 👑",
     T("✅ Payment received. Your subscription was extended by one week until {T1}.\nYou will receive new signals as soon as they are issued 👑",
       "✅ پرداخت با موفقیت انجام شد و اشتراک شما یک هفته تا {T1} تمدید شد.\nتوصیه‌های جدید به محض انتشار برای شما ارسال می‌شود 👑",
       "✅ Pago recibido. Tu suscripción se extendió una semana hasta el {T1}.\nRecibirás las nuevas señales en cuanto se publiquen 👑",
       "✅ Оплата получена. Ваша подписка продлена на неделю до {T1}.\nНовые сигналы будут приходить сразу после публикации 👑")),
    (r"🎁 عرض خاص لك: مدّد تجربتك في بوت الصفوة أسبوعًا كاملًا بـ ([\d.]+) دولار فقط\.\nستصلك جميع التوصيات الجديدة لمدة 7 أيام من لحظة التفعيل\.\n\nالدفع آمن عبر Whop\.",
     T("🎁 A special offer for you: extend your Al-Safwa Bot trial for a full week for only {1} USD.\nYou will receive all new signals for 7 days from the moment of activation.\n\nSecure payment via Whop.",
       "🎁 پیشنهاد ویژه برای شما: دوره آزمایشی ربات الصفوه را یک هفته کامل فقط با {1} دلار تمدید کنید.\nبه مدت ۷ روز از لحظه فعال‌سازی همه توصیه‌های جدید را دریافت می‌کنید.\n\nپرداخت امن از طریق Whop.",
       "🎁 Una oferta especial para ti: extiende tu prueba de Al-Safwa Bot una semana completa por solo {1} USD.\nRecibirás todas las nuevas recomendaciones durante 7 días desde el momento de la activación.\n\nPago seguro a través de Whop.",
       "🎁 Специальное предложение: продлите пробный период в боте Al-Safwa на целую неделю всего за {1} USD.\nВы будете получать все новые рекомендации в течение 7 дней с момента активации.\n\nБезопасная оплата через Whop.")),
    (r"🎁 تمديد أسبوع — ([\d.]+)\$",
     T("🎁 Extend one week — {1}$", "🎁 تمدید یک هفته — {1}$", "🎁 Extender una semana — {1}$", "🎁 Продлить на неделю — {1}$")),
    (r"✅ تم استلام الدفع بنجاح، وتم تفعيل اشتراكك الشهري حتى (.+?)\.\nستصلك التوصيات الجديدة فور صدورها 👑",
     T("✅ Payment received. Your monthly subscription is active until {T1}.\nYou will receive new signals as soon as they are issued 👑",
       "✅ پرداخت با موفقیت انجام شد و اشتراک ماهانه شما تا {T1} فعال شد.\nتوصیه‌های جدید به محض انتشار برای شما ارسال می‌شود 👑",
       "✅ Pago recibido. Tu suscripción mensual está activa hasta el {T1}.\nRecibirás las nuevas señales en cuanto se publiquen 👑",
       "✅ Оплата получена. Ваша месячная подписка активна до {T1}.\nНовые сигналы будут приходить сразу после публикации 👑")),
    (r"✅ تم استلام الدفع بنجاح، وأُضيفت (\d+) توصية إلى رصيدك\.\nرصيدك الآن: (\d+) توصية\. ستصلك التوصيات الجديدة فور صدورها 👑",
     T("✅ Payment received. {1} signals were added to your balance.\nYour balance is now {2} signals. You will receive new signals as soon as they are issued 👑",
       "✅ پرداخت با موفقیت انجام شد و {1} توصیه به اعتبار شما اضافه شد.\nاعتبار فعلی شما: {2} توصیه. توصیه‌های جدید به محض انتشار ارسال می‌شود 👑",
       "✅ Pago recibido. Se añadieron {1} señales a tu saldo.\nTu saldo ahora es de {2} señales. Recibirás las nuevas señales en cuanto se publiquen 👑",
       "✅ Оплата получена. На ваш баланс добавлено сигналов: {1}.\nТеперь на балансе сигналов: {2}. Новые сигналы будут приходить сразу после публикации 👑")),
    (r"✅ تمت إضافة (\d+) توصية إلى رصيدك\. رصيدك الآن: (\d+) توصية\.",
     T("✅ {1} signals were added to your balance. Your balance is now {2} signals.",
       "✅ {1} توصیه به اعتبار شما اضافه شد. اعتبار فعلی شما: {2} توصیه.",
       "✅ Se añadieron {1} señales a tu saldo. Tu saldo ahora es de {2} señales.",
       "✅ На ваш баланс добавлено сигналов: {1}. Теперь на балансе сигналов: {2}.")),
    (r"رقم حسابك \(ID\): (\d+)",
     T("Your account number (ID): {1}", "شماره حساب شما (ID): {1}", "Tu número de cuenta (ID): {1}", "Номер вашего аккаунта (ID): {1}")),
    # التجربة
    (r"أهلًا بك في الصفوة 👑\n🎁 تم تفعيل تجربتك المجانية تلقائيًا: ستصلك مجموعة من توصياتنا اليومية هنا فور صدورها حتى تحقيق (\d+) توصيات ناجحة "
     r"\(التوصية الناجحة = وصلت للهدف الأول\)\.",
     T("Welcome to Al-Safwa 👑\n🎁 Your free trial has been activated automatically: you will receive a share of our daily signals here as soon as they are issued, until {1} signals succeed (a successful signal = reached Target 1).",
       "به الصفوه خوش آمدید 👑\n🎁 دوره آزمایشی رایگان شما به طور خودکار فعال شد: بخشی از توصیه‌های روزانه ما به محض انتشار همین‌جا برای شما ارسال می‌شود تا زمانی که {1} توصیه موفق شود (توصیه موفق = رسیدن به هدف اول).",
       "Bienvenido a Al-Safwa 👑\n🎁 Tu prueba gratuita se activó automáticamente: recibirás una parte de nuestras señales diarias aquí en cuanto se publiquen, hasta que {1} señales tengan éxito (señal exitosa = alcanzó el objetivo 1).",
       "Добро пожаловать в Al-Safwa 👑\n🎁 Ваш бесплатный пробный период активирован автоматически: часть наших ежедневных сигналов будет приходить сюда сразу после публикации, пока {1} сигналов не станут успешными (успешный сигнал = достигнута цель 1).")),
    (r"🎉 تم تفعيل التجربة المجانية: ستصلك مجموعة من توصياتنا اليومية حتى تحقيق (\d+) توصيات ناجحة \(التوصية الناجحة = وصلت للهدف الأول\)\.\n"
     r"ستصلك التوصيات الجديدة هنا فور صدورها\.\nوبعد انتهاء التجربة يمكنك الاشتراك بباقات التوصيات من «💳 اشترك الآن»\.",
     T("🎉 Your free trial is active: you will receive a share of our daily signals until {1} signals succeed (a successful signal = reached Target 1).\nNew signals will arrive here as soon as they are issued.\nWhen the trial ends, you can subscribe from “💳 Subscribe now”.",
       "🎉 دوره آزمایشی رایگان فعال شد: بخشی از توصیه‌های روزانه ما را تا زمانی که {1} توصیه موفق شود دریافت می‌کنید (توصیه موفق = رسیدن به هدف اول).\nتوصیه‌های جدید به محض انتشار همین‌جا ارسال می‌شود.\nپس از پایان دوره آزمایشی می‌توانید از «💳 اکنون مشترک شوید» اشتراک بگیرید.",
       "🎉 Tu prueba gratuita está activa: recibirás una parte de nuestras señales diarias hasta que {1} señales tengan éxito (señal exitosa = alcanzó el objetivo 1).\nLas nuevas señales llegarán aquí en cuanto se publiquen.\nCuando termine la prueba, puedes suscribirte desde «💳 Suscríbete ahora».",
       "🎉 Пробный период активирован: часть наших ежедневных сигналов будет приходить, пока {1} сигналов не станут успешными (успешный сигнал = достигнута цель 1).\nНовые сигналы будут приходить сюда сразу после публикации.\nПосле окончания пробного периода вы можете оформить подписку через «💳 Подписаться».")),
    # النتايج
    (r"📊 نتائج توصياتك — (\S+) (\d{4})",
     T("📊 Your signal results — {M1} {2}", "📊 نتایج توصیه‌های شما — {M1} {2}", "📊 Resultados de tus señales — {M1} de {2}",
       "📊 Результаты ваших сигналов — {M1} {2}")),
    (r"• (\d+) توصية: (\d+) حققت أهدافها، و(\d+) ضربت وقف الخسارة، و(\d+) أُغلقت نهاية اليوم، و(\d+) ما زالت مفتوحة\.",
     T("• {1} signals: {2} hit their targets, {3} hit the stop loss, {4} closed at end of day, and {5} are still open.",
       "• {1} توصیه: {2} به هدف رسیدند، {3} به حد ضرر خوردند، {4} در پایان روز بسته شدند و {5} هنوز باز هستند.",
       "• {1} señales: {2} alcanzaron sus objetivos, {3} tocaron el stop loss, {4} se cerraron al final del día y {5} siguen abiertas.",
       "• {1} сигналов: {2} достигли целей, {3} сработал стоп-лосс, {4} закрыты в конце дня, {5} ещё открыты.")),
    (r"• (\d+) توصية: (\d+) حققت أهدافها، و(\d+) ضربت وقف الخسارة، و(\d+) أُغلقت نهاية اليوم\.",
     T("• {1} signals: {2} hit their targets, {3} hit the stop loss, and {4} closed at end of day.",
       "• {1} توصیه: {2} به هدف رسیدند، {3} به حد ضرر خوردند و {4} در پایان روز بسته شدند.",
       "• {1} señales: {2} alcanzaron sus objetivos, {3} tocaron el stop loss y {4} se cerraron al final del día.",
       "• {1} сигналов: {2} достигли целей, {3} сработал стоп-лосс, {4} закрыты в конце дня.")),
    (r"• إجمالي العائد (\S+)، أي بمتوسط (\S+) للتوصية\.",
     T("• Total return {1}, an average of {2} per signal.", "• مجموع بازده {1}، یعنی میانگین {2} برای هر توصیه.",
       "• Rentabilidad total {1}, un promedio de {2} por señal.", "• Общая доходность {1}, в среднем {2} на сигнал.")),
    (r"(?m)^   - (\d+) (يناير|فبراير|مارس|أبريل|مايو|يونيو|يوليو|أغسطس|سبتمبر|أكتوبر|نوفمبر|ديسمبر): (\S+)$",
     T("   - {M2} {1}: {3}", "   - {1} {M2}: {3}", "   - {1} de {M2}: {3}", "   - {1} {M2}: {3}")),
    (r"نسبة النجاح: (\S+) \((\d+) من (\d+)\)",
     T("Success rate: {1} ({2} of {3})", "نرخ موفقیت: {1} ({2} از {3})", "Tasa de éxito: {1} ({2} de {3})",
       "Доля успешных: {1} ({2} из {3})")),
    (r"📈 توصيات جلسة (\S+) — (.+)",
     T("📈 Signals for the {1} session — {T2}", "📈 توصیه‌های جلسه {1} — {T2}", "📈 Señales de la sesión del {1} — {T2}",
       "📈 Сигналы сессии {1} — {T2}")),
    # نظرة قبل الافتتاح
    (r"(?m)^(الاثنين|الثلاثاء|الأربعاء|الخميس|الجمعة|السبت|الأحد) (\d+) (\S+)$",
     T("{D1}, {M3} {2}", "{D1} {2} {M3}", "{D1}, {2} de {M3}", "{D1}, {2} {M3}")),
    (r"مقاومة: (\S+) \(أعلى سعر أمس\)",
     T("Resistance: {1} (yesterday's high)", "مقاومت: {1} (بالاترین قیمت دیروز)", "Resistencia: {1} (máximo de ayer)",
       "Сопротивление: {1} (максимум вчера)")),
    (r"دعم: (\S+) \(أقل سعر أمس\)",
     T("Support: {1} (yesterday's low)", "حمایت: {1} (پایین‌ترین قیمت دیروز)", "Soporte: {1} (mínimo de ayer)",
       "Поддержка: {1} (минимум вчера)")),
    (r"إغلاق أمس: (\S+)",
     T("Yesterday's close: {1}", "قیمت پایانی دیروز: {1}", "Cierre de ayer: {1}", "Закрытие вчера: {1}")),
    (r"⇐ الثبات فوق (\S+) إيجابي، وكسر (\S+) يستدعي الحذر",
     T("⇐ Holding above {1} is positive; a break below {2} calls for caution",
       "⇐ تثبیت بالای {1} مثبت است و شکست {2} نیاز به احتیاط دارد",
       "⇐ Mantenerse por encima de {1} es positivo; perder {2} exige precaución",
       "⇐ Удержание выше {1} — позитивно, пробой {2} требует осторожности")),
    (r"(✅|⚠️) (\d+) من (\d+) وصلت الهدف",
     T("{1} {2} of {3} reached a target", "{1} {2} از {3} به هدف رسیدند", "{1} {2} de {3} alcanzaron un objetivo",
       "{1} {2} из {3} достигли цели")),
    (r" \(منها (\d+) حققت الهدف الثاني أو أعلى\)",
     T(" ({1} of them reached Target 2 or higher)", " ({1} مورد به هدف دوم یا بالاتر رسیدند)",
       " ({1} de ellas alcanzaron el objetivo 2 o más)", " (из них {1} достигли цели 2 или выше)")),
    (r"🕒 تبدأ التوصيات من الساعة (\S+) بتوقيت نيويورك",
     T("🕒 Signals start at {1} New York time", "🕒 توصیه‌ها از ساعت {1} به وقت نیویورک شروع می‌شوند",
       "🕒 Las señales empiezan a las {1} hora de Nueva York", "🕒 Сигналы начинаются в {1} по нью-йоркскому времени")),
    # أعداد
    (r"(\d+) (توصيات|توصية)", T("{1} signals", "{1} توصیه", "{1} señales", "{1} {RU:сигнал,сигнала,сигналов}")),
    (r"(\d+) (جلسات|جلسة)", T("{1} sessions", "{1} جلسه", "{1} sesiones", "{1} {RU:сессия,сессии,сессий}")),
    (r"(\d+) (أيام|يومًا|يوم)", T("{1} days", "{1} روز", "{1} días", "{1} {RU:день,дня,дней}")),
    (r"(\d+) (أشهر|شهور|شهر)", T("{1} months", "{1} ماه", "{1} meses", "{1} {RU:месяц,месяца,месяцев}")),
]

# ---------- ٣) عبارات ثابتة ----------
PHRASES = {
    # استشارة الخبير (1$)
    "🧑\u200d💼 استشر خبيرًا — 1$": T("🧑\u200d💼 Consult an Expert — $1", "🧑\u200d💼 مشاوره با کارشناس — ۱ دلار",
                                    "🧑\u200d💼 Consulta a un experto — 1 $", "🧑\u200d💼 Консультация эксперта — $1"),
    "استشر خبيرًا مقابل 1$": T("Consult an expert for $1", "مشاوره با کارشناس با ۱ دلار", "Consulta a un experto por 1 $",
                               "Консультация эксперта за $1"),
    "🧑\u200d💼 استشر خبير الصفوة\n": T("🧑\u200d💼 Consult an Al-Safwa Expert\n", "🧑\u200d💼 مشاوره با کارشناس الصفوه\n",
                                       "🧑\u200d💼 Consulta a un experto de Al-Safwa\n", "🧑\u200d💼 Консультация эксперта Al-Safwa\n"),
    "💵 دولار واحد فقط لكل استشارة!": T("💵 ONLY $1 PER CONSULTATION!", "💵 فقط ۱ دلار برای هر مشاوره!",
                                       "💵 ¡SOLO 1 $ POR CONSULTA!", "💵 ВСЕГО $1 ЗА КОНСУЛЬТАЦИЮ!"),
    "احصل على توجيه استثماري مخصص مباشرة من خبرائنا في سوق الأسهم.": T(
        "Get personalized investment guidance directly from our stock market experts.",
        "راهنمایی سرمایه‌گذاری اختصاصی را مستقیماً از کارشناسان بازار سهام ما دریافت کنید.",
        "Recibe orientación de inversión personalizada directamente de nuestros expertos en bolsa.",
        "Получите персональные инвестиционные рекомендации напрямую от наших экспертов фондового рынка."),
    "اسأل خبراءنا عن:": T("Ask our experts about:", "از کارشناسان ما بپرسید درباره:", "Pregunta a nuestros expertos sobre:",
                          "Спросите наших экспертов о:"),
    "📊 محفظتك الاستثمارية": T("📊 Your investment portfolio", "📊 سبد سرمایه‌گذاری شما", "📊 Tu cartera de inversión",
                              "📊 Вашем инвестиционном портфеле"),
    "📈 أي سهم تملكه أو تنوي شراءه": T("📈 Any stock you own or plan to buy", "📈 هر سهمی که دارید یا قصد خرید آن را دارید",
                                      "📈 Cualquier acción que tengas o pienses comprar", "📈 Любой акции, которая у вас есть или которую вы планируете купить"),
    "💰 استراتيجيتك الاستثمارية": T("💰 Your investment strategy", "💰 استراتژی سرمایه‌گذاری شما", "💰 Tu estrategia de inversión",
                                   "💰 Вашей инвестиционной стратегии"),
    "🌐 حالة السوق الحالية والفرص المتاحة": T("🌐 Current market conditions and opportunities", "🌐 وضعیت فعلی بازار و فرصت‌ها",
                                             "🌐 La situación actual del mercado y las oportunidades", "🌐 Текущей ситуации на рынке и возможностях"),
    "اتخذ قرارات استثمارية أكثر وعيًا.": T("Make more informed investment decisions.", "تصمیم‌های سرمایه‌گذاری آگاهانه‌تری بگیرید.",
                                          "Toma decisiones de inversión más informadas.", "Принимайте более взвешенные инвестиционные решения."),
    "👇 استشر خبيرًا الآن بدولار واحد فقط!": T("👇 Consult an Expert Now for Just $1!", "👇 همین حالا فقط با ۱ دلار با کارشناس مشاوره کنید!",
                                             "👇 ¡Consulta a un experto ahora por solo 1 $!", "👇 Проконсультируйтесь с экспертом сейчас всего за $1!"),
    "🎧 خدمة العملاء متاحة للمشتركين فقط.\nاشترك من «💳 اشترك الآن» لتتمكن من التواصل مع فريق الصفوة، أو اضغط «🧑\u200d💼 استشر خبيرًا — 1$» لسؤال خبير.": T(
        "🎧 Customer support is available to subscribers only.\nSubscribe from “💳 Subscribe now” to contact the Al-Safwa team, or tap “🧑\u200d💼 Consult an Expert — $1” to ask an expert.",
        "🎧 پشتیبانی مشتریان فقط برای مشترکان در دسترس است.\nبرای ارتباط با تیم الصفوه از «💳 اکنون مشترک شوید» اشتراک بگیرید، یا برای پرسیدن از کارشناس «🧑\u200d💼 مشاوره با کارشناس — ۱ دلار» را بزنید.",
        "🎧 La atención al cliente está disponible solo para suscriptores.\nSuscríbete desde «💳 Suscríbete ahora» para contactar con el equipo de Al-Safwa, o pulsa «🧑\u200d💼 Consulta a un experto — 1 $» para preguntar a un experto.",
        "🎧 Поддержка доступна только подписчикам.\nОформите подписку через «💳 Подписаться», чтобы связаться с командой Al-Safwa, или нажмите «🧑\u200d💼 Консультация эксперта — $1», чтобы задать вопрос эксперту."),
    # الأزرار والقايمة
    "💳 اشترك الآن": T("💳 Subscribe now", "💳 اکنون مشترک شوید", "💳 Suscríbete ahora", "💳 Подписаться"),
    "🧑‍💼 طلب متابعة مع خبير": T("🧑‍💼 Talk to an expert", "🧑‍💼 درخواست مشاوره با کارشناس",
                                     "🧑‍💼 Hablar con un experto", "🧑‍💼 Консультация эксперта"),
    "☀️ نظرة قبل الافتتاح": T("☀️ Pre-market view", "☀️ نگاه پیش از بازگشایی", "☀️ Visión previa a la apertura", "☀️ Обзор перед открытием"),
    "📈 توصياتي اليوم": T("📈 My signals today", "📈 توصیه‌های امروز من", "📈 Mis señales de hoy", "📈 Мои сигналы сегодня"),
    "📊 نتائج توصياتي": T("📊 My results", "📊 نتایج توصیه‌های من", "📊 Mis resultados", "📊 Мои результаты"),
    "👤 حسابي": T("👤 My account", "👤 حساب من", "👤 Mi cuenta", "👤 Мой аккаунт"),
    "🎧 خدمة العملاء": T("🎧 Customer support", "🎧 پشتیبانی مشتریان", "🎧 Atención al cliente", "🎧 Поддержка"),
    "💬 خدمة العملاء": T("💬 Customer support", "💬 پشتیبانی مشتریان", "💬 Atención al cliente", "💬 Поддержка"),
    "📅 الاشتراك الشهري": T("📅 Monthly subscription", "📅 اشتراک ماهانه", "📅 Suscripción mensual", "📅 Месячная подписка"),
    "⬅️ القائمة": T("⬅️ Menu", "⬅️ منو", "⬅️ Menú", "⬅️ Меню"),
    "⬅️ توصياتي اليوم": T("⬅️ My signals today", "⬅️ توصیه‌های امروز من", "⬅️ Mis señales de hoy", "⬅️ Мои сигналы сегодня"),
    "📱 مشاركة رقمي": T("📱 Share my number", "📱 اشتراک‌گذاری شماره من", "📱 Compartir mi número", "📱 Поделиться номером"),
    # أوامر القايمة
    "بدء الاستخدام": T("Start", "شروع", "Empezar", "Начать"),
    "نظرة قبل الافتتاح": T("Pre-market view", "نگاه پیش از بازگشایی", "Visión previa a la apertura", "Обзор перед открытием"),
    "توصياتي اليوم": T("My signals today", "توصیه‌های امروز من", "Mis señales de hoy", "Мои сигналы сегодня"),
    "نتائج توصياتي هذا الشهر": T("My results this month", "نتایج توصیه‌های من در این ماه", "Mis resultados de este mes",
                                 "Мои результаты за месяц"),
    "الاشتراك الآن": T("Subscribe now", "اکنون مشترک شوید", "Suscríbete ahora", "Подписаться"),
    "اشترك الآن": T("Subscribe now", "اکنون مشترک شوید", "Suscríbete ahora", "Подписаться"),
    "بيانات اشتراكي": T("My subscription", "اطلاعات اشتراک من", "Mi suscripción", "Моя подписка"),
    "طلب متابعة مع خبير": T("Talk to an expert", "درخواست مشاوره با کارشناس", "Hablar con un experto", "Консультация эксперта"),
    "خدمة العملاء": T("Customer support", "پشتیبانی مشتریان", "Atención al cliente", "Поддержка"),
    # الاشتراك
    "\nجميع التوصيات لمدة شهر كامل من لحظة التفعيل.\n\n": T(
        "\nAll signals for a full month from the moment of activation.\n\n",
        "\nهمه توصیه‌ها به مدت یک ماه کامل از لحظه فعال‌سازی.\n\n",
        "\nTodas las señales durante un mes completo desde la activación.\n\n",
        "\nВсе сигналы в течение полного месяца с момента активации.\n\n"),
    " دولار": T(" USD", " دلار", " USD", " USD"),
    "اختر طريقة الاشتراك:\n\n": T("Choose how to subscribe:\n\n", "روش اشتراک را انتخاب کنید:\n\n",
                                 "Elige cómo suscribirte:\n\n", "Выберите способ подписки:\n\n"),
    "\nيمكنك شراء أكثر من باقة، ويُضاف رصيدها تلقائيًا بعد الدفع.\n\n": T(
        "\nYou can buy more than one package; the balance is added automatically after payment.\n\n",
        "\nمی‌توانید بیش از یک بسته بخرید؛ اعتبار آن پس از پرداخت به طور خودکار اضافه می‌شود.\n\n",
        "\nPuedes comprar más de un paquete; el saldo se añade automáticamente tras el pago.\n\n",
        "\nМожно купить несколько пакетов — баланс пополнится автоматически после оплаты.\n\n"),
    "الدفع آمن عبر Whop.": T("Secure payment via Whop.", "پرداخت امن از طریق Whop.", "Pago seguro a través de Whop.",
                              "Безопасная оплата через Whop."),
    "💳 اضغط الزر التالي لإتمام الاشتراك والدفع بأمان عبر Whop.": T(
        "💳 Tap the button below to complete your subscription and pay securely via Whop.",
        "💳 برای تکمیل اشتراک و پرداخت امن از طریق Whop، دکمه زیر را بزنید.",
        "💳 Pulsa el botón de abajo para completar la suscripción y pagar de forma segura a través de Whop.",
        "💳 Нажмите кнопку ниже, чтобы оформить подписку и безопасно оплатить через Whop."),
    "🔔 تبقى في رصيدك توصيتان. يمكنك الاشتراك الشهري في أي وقت من «💳 اشترك الآن».": T(
        "🔔 You have 2 signals left in your balance. You can get the monthly subscription anytime from “💳 Subscribe now”.",
        "🔔 ۲ توصیه در اعتبار شما باقی مانده است. هر زمان بخواهید می‌توانید از «💳 اکنون مشترک شوید» اشتراک ماهانه بگیرید.",
        "🔔 Te quedan 2 señales en tu saldo. Puedes suscribirte al plan mensual cuando quieras desde «💳 Suscríbete ahora».",
        "🔔 На балансе осталось 2 сигнала. Месячную подписку можно оформить в любое время через «💳 Подписаться»."),
    "🔔 تبقى في رصيدك توصيتان. يمكنك إضافة باقة جديدة في أي وقت من «💳 اشترك الآن».": T(
        "🔔 You have 2 signals left in your balance. You can add a new package anytime from “💳 Subscribe now”.",
        "🔔 ۲ توصیه در اعتبار شما باقی مانده است. هر زمان بخواهید می‌توانید از «💳 اکنون مشترک شوید» بسته جدید اضافه کنید.",
        "🔔 Te quedan 2 señales en tu saldo. Puedes añadir un nuevo paquete cuando quieras desde «💳 Suscríbete ahora».",
        "🔔 На балансе осталось 2 сигнала. Новый пакет можно добавить в любое время через «💳 Подписаться»."),
    "وصلنا طلبك من قبل ✅ وتم تذكير الفريق، وسنتواصل معك في أقرب وقت.": T(
        "We already have your request ✅ The team has been reminded and will contact you soon.",
        "درخواست شما قبلاً رسیده است ✅ به تیم یادآوری شد و به زودی با شما تماس می‌گیریم.",
        "Ya recibimos tu solicitud ✅ Se lo recordamos al equipo y te contactaremos pronto.",
        "Ваш запрос уже получен ✅ Мы напомнили команде и скоро свяжемся с вами."),
    "✅ وصل طلب الاشتراك، وسيتواصل معك فريق الصفوة هنا على تيليجرام في أقرب وقت لتوضيح تفاصيل الاشتراك والدفع.\n"
    "من فضلك لا ترسل بيانات بطاقتك داخل تليجرام.": T(
        "✅ Your subscription request was received. The Al-Safwa team will contact you here on Telegram soon to explain the subscription and payment details.\nPlease do not send your card details on Telegram.",
        "✅ درخواست اشتراک شما رسید. تیم الصفوه به زودی همین‌جا در تلگرام با شما تماس می‌گیرد تا جزئیات اشتراک و پرداخت را توضیح دهد.\nلطفاً اطلاعات کارت خود را در تلگرام ارسال نکنید.",
        "✅ Recibimos tu solicitud de suscripción. El equipo de Al-Safwa te contactará aquí en Telegram pronto para explicarte los detalles de la suscripción y el pago.\nPor favor, no envíes los datos de tu tarjeta por Telegram.",
        "✅ Запрос на подписку получен. Команда Al-Safwa скоро свяжется с вами здесь, в Telegram, и расскажет об условиях подписки и оплаты.\nПожалуйста, не отправляйте данные карты в Telegram."),
    "\n\n📱 إذا رغبت في التواصل معك على واتساب، اضغط زر «📱 مشاركة رقمي» بالأسفل (اختياري).": T(
        "\n\n📱 If you'd like us to contact you on WhatsApp, tap “📱 Share my number” below (optional).",
        "\n\n📱 اگر مایلید از طریق واتساپ با شما تماس بگیریم، دکمه «📱 اشتراک‌گذاری شماره من» را در پایین بزنید (اختیاری).",
        "\n\n📱 Si quieres que te contactemos por WhatsApp, pulsa «📱 Compartir mi número» abajo (opcional).",
        "\n\n📱 Если хотите, чтобы мы связались с вами в WhatsApp, нажмите «📱 Поделиться номером» ниже (необязательно)."),
    # الحساب
    "حالة الاشتراك: غير نشط. يمكنك الاشتراك من «💳 اشترك الآن».": T(
        "Subscription status: inactive. You can subscribe from “💳 Subscribe now”.",
        "وضعیت اشتراک: غیرفعال. می‌توانید از «💳 اکنون مشترک شوید» اشتراک بگیرید.",
        "Estado de la suscripción: inactiva. Puedes suscribirte desde «💳 Suscríbete ahora».",
        "Статус подписки: неактивна. Оформить подписку можно через «💳 Подписаться»."),
    "👤 بيانات اشتراكك": T("👤 Your subscription", "👤 اطلاعات اشتراک شما", "👤 Tu suscripción", "👤 Ваша подписка"),
    "\nℹ️ التوصية التي تضرب وقف الخسارة نعوّضك عنها بتوصية، والتوصية التي لا تُفعَّل لا تُحتسب.": T(
        "\nℹ️ A signal that hits its stop loss is replaced with another signal, and a signal that is never activated is not counted.",
        "\nℹ️ توصیه‌ای که به حد ضرر برسد با یک توصیه دیگر جبران می‌شود و توصیه‌ای که فعال نشود حساب نمی‌شود.",
        "\nℹ️ Una señal que toca el stop loss se compensa con otra señal, y una señal que no se activa no se cuenta.",
        "\nℹ️ Сигнал, сработавший по стоп-лоссу, компенсируется другим сигналом, а неактивированный сигнал не засчитывается."),
    "أقل من يوم": T("less than a day", "کمتر از یک روز", "menos de un día", "меньше дня"),
    "يوم واحد": T("1 day", "۱ روز", "1 día", "1 день"),
    "يومان": T("2 days", "۲ روز", "2 días", "2 дня"),
    "توصية واحدة": T("1 signal", "۱ توصیه", "1 señal", "1 сигнал"),
    "توصيتان": T("2 signals", "۲ توصیه", "2 señales", "2 сигнала"),
    "جلسة واحدة": T("1 session", "۱ جلسه", "1 sesión", "1 сессия"),
    "جلستين": T("2 sessions", "۲ جلسه", "2 sesiones", "2 сессии"),
    "شهر واحدة": T("1 month", "۱ ماه", "1 mes", "1 месяц"),
    "شهران": T("2 months", "۲ ماه", "2 meses", "2 месяца"),
    "يوم واحدة": T("1 day", "۱ روز", "1 día", "1 день"),
    # انتهاء الاشتراك
    "✅ تم تفعيل اشتراكك، وستصلك التوصيات الجديدة فور صدورها.": T(
        "✅ Your subscription is active, and you will receive new signals as soon as they are issued.",
        "✅ اشتراک شما فعال شد و توصیه‌های جدید به محض انتشار برای شما ارسال می‌شود.",
        "✅ Tu suscripción está activa y recibirás las nuevas señales en cuanto se publiquen.",
        "✅ Ваша подписка активна, новые сигналы будут приходить сразу после публикации."),
    "انتهى اشتراكك الشهري. يسعدنا استمرارك معنا؛ اضغط «اشترك الآن» لتجديد الاشتراك.": T(
        "Your monthly subscription has ended. We'd be glad to have you continue with us — tap “Subscribe now” to renew.",
        "اشتراک ماهانه شما تمام شد. خوشحال می‌شویم همراه ما بمانید؛ برای تمدید «اکنون مشترک شوید» را بزنید.",
        "Tu suscripción mensual ha terminado. Nos encantaría que siguieras con nosotros: pulsa «Suscríbete ahora» para renovarla.",
        "Ваша месячная подписка закончилась. Будем рады, если вы останетесь с нами — нажмите «Подписаться», чтобы продлить."),
    "انتهى رصيدك من التوصيات. يسعدنا استمرارك معنا؛ اضغط «اشترك الآن» لإضافة باقة جديدة.": T(
        "Your signal balance has run out. We'd be glad to have you continue with us — tap “Subscribe now” to add a new package.",
        "اعتبار توصیه‌های شما تمام شد. خوشحال می‌شویم همراه ما بمانید؛ برای افزودن بسته جدید «اکنون مشترک شوید» را بزنید.",
        "Se agotó tu saldo de señales. Nos encantaría que siguieras con nosotros: pulsa «Suscríbete ahora» para añadir un nuevo paquete.",
        "Баланс сигналов закончился. Будем рады, если вы останетесь с нами — нажмите «Подписаться», чтобы добавить новый пакет."),
    "انتهى رصيدك من التوصيات. يسعدنا استمرارك معنا؛ اضغط «اشترك الآن» للاشتراك الشهري.": T(
        "Your signal balance has run out. We'd be glad to have you continue with us — tap “Subscribe now” for the monthly subscription.",
        "اعتبار توصیه‌های شما تمام شد. خوشحال می‌شویم همراه ما بمانید؛ برای اشتراک ماهانه «اکنون مشترک شوید» را بزنید.",
        "Se agotó tu saldo de señales. Nos encantaría que siguieras con nosotros: pulsa «Suscríbete ahora» para la suscripción mensual.",
        "Баланс сигналов закончился. Будем рады, если вы останетесь с нами — нажмите «Подписаться», чтобы оформить месячную подписку."),
    "انتهت فترة التجربة المجانية": T("Your free trial has ended", "دوره آزمایشی رایگان شما تمام شد",
                                    "Tu prueba gratuita ha terminado", "Ваш бесплатный пробный период закончился"),
    "انتهى اشتراكك": T("Your subscription has ended", "اشتراک شما تمام شد", "Tu suscripción ha terminado", "Ваша подписка закончилась"),
    "\nاضغط «اشترك الآن» لإتمام الاشتراك.": T("\nTap “Subscribe now” to complete your subscription.",
                                             "\nبرای تکمیل اشتراک «اکنون مشترک شوید» را بزنید.",
                                             "\nPulsa «Suscríbete ahora» para completar la suscripción.",
                                             "\nНажмите «Подписаться», чтобы оформить подписку."),
    # خدمة العملاء والخبير
    "للتواصل مع خدمة عملاء الصفوة، اضغط الزر التالي لفتح المحادثة مع ممثلنا.": T(
        "To contact Al-Safwa customer support, tap the button below to open a chat with our representative.",
        "برای ارتباط با پشتیبانی الصفوه، دکمه زیر را بزنید تا گفتگو با نماینده ما باز شود.",
        "Para contactar con atención al cliente de Al-Safwa, pulsa el botón de abajo para abrir el chat con nuestro representante.",
        "Чтобы связаться с поддержкой Al-Safwa, нажмите кнопку ниже и откройте чат с нашим представителем."),
    "🎧 خدمة العملاء\nاكتب رسالتك هنا مباشرة وسيتم تحويلها إلى فريق الصفوة، وسنرد عليك في أقرب وقت.": T(
        "🎧 Customer support\nWrite your message here and it will be forwarded to the Al-Safwa team. We will reply as soon as possible.",
        "🎧 پشتیبانی مشتریان\nپیام خود را همین‌جا بنویسید تا برای تیم الصفوه ارسال شود؛ در اولین فرصت پاسخ می‌دهیم.",
        "🎧 Atención al cliente\nEscribe tu mensaje aquí y se enviará al equipo de Al-Safwa. Te responderemos lo antes posible.",
        "🎧 Поддержка\nНапишите сообщение здесь — мы передадим его команде Al-Safwa и ответим как можно скорее."),
    "✅ وصلت رسالتك إلى فريق الصفوة، وسنرد عليك في أقرب وقت.": T(
        "✅ Your message has reached the Al-Safwa team. We will reply as soon as possible.",
        "✅ پیام شما به تیم الصفوه رسید و در اولین فرصت پاسخ می‌دهیم.",
        "✅ Tu mensaje llegó al equipo de Al-Safwa. Te responderemos lo antes posible.",
        "✅ Ваше сообщение получено командой Al-Safwa. Мы ответим как можно скорее."),
    "🧑‍💼 وصل طلبك للمتابعة مع خبير من فريق الصفوة ✅\n\nحتى يتواصل معك الخبير:\n"
    "📱 اضغط زر «📱 مشاركة رقمي» بالأسفل لمشاركة رقم تيليجرام،\n💬 أو اكتب رقم واتساب مع كود الدولة، مثال: ‎+201001234567": T(
        "🧑‍💼 Your request to talk to an Al-Safwa expert was received ✅\n\nSo the expert can contact you:\n📱 tap “📱 Share my number” below to share your Telegram number,\n💬 or type your WhatsApp number with the country code, e.g. ‎+201001234567",
        "🧑‍💼 درخواست مشاوره شما با کارشناس الصفوه رسید ✅\n\nبرای اینکه کارشناس با شما تماس بگیرد:\n📱 دکمه «📱 اشتراک‌گذاری شماره من» را در پایین بزنید تا شماره تلگرام شما ارسال شود،\n💬 یا شماره واتساپ خود را با کد کشور بنویسید، مثال: ‎+201001234567",
        "🧑‍💼 Recibimos tu solicitud para hablar con un experto de Al-Safwa ✅\n\nPara que el experto te contacte:\n📱 pulsa «📱 Compartir mi número» abajo para compartir tu número de Telegram,\n💬 o escribe tu número de WhatsApp con el código de país, por ejemplo: ‎+201001234567",
        "🧑‍💼 Ваш запрос на консультацию эксперта Al-Safwa получен ✅\n\nЧтобы эксперт мог связаться с вами:\n📱 нажмите «📱 Поделиться номером» ниже, чтобы отправить номер Telegram,\n💬 или напишите номер WhatsApp с кодом страны, например: ‎+201001234567"),
    "✅ شكرًا لك، سيتواصل معك الخبير على واتساب على هذا الرقم.": T(
        "✅ Thank you, the expert will contact you on WhatsApp at this number.",
        "✅ متشکریم، کارشناس از طریق واتساپ با این شماره با شما تماس می‌گیرد.",
        "✅ Gracias, el experto te contactará por WhatsApp en este número.",
        "✅ Спасибо, эксперт свяжется с вами в WhatsApp по этому номеру."),
    "✅ شكرًا لك، سيتواصل معك الخبير على هذا الرقم.\n💬 إذا كان رقم واتساب مختلفًا، اكتبه هنا مع كود الدولة، مثال: ‎+201001234567": T(
        "✅ Thank you, the expert will contact you at this number.\n💬 If your WhatsApp number is different, type it here with the country code, e.g. ‎+201001234567",
        "✅ متشکریم، کارشناس با این شماره با شما تماس می‌گیرد.\n💬 اگر شماره واتساپ شما متفاوت است، آن را با کد کشور همین‌جا بنویسید، مثال: ‎+201001234567",
        "✅ Gracias, el experto te contactará en este número.\n💬 Si tu número de WhatsApp es otro, escríbelo aquí con el código de país, por ejemplo: ‎+201001234567",
        "✅ Спасибо, эксперт свяжется с вами по этому номеру.\n💬 Если номер WhatsApp другой, напишите его здесь с кодом страны, например: ‎+201001234567"),
    "✅ شكرًا لك، سيتواصل معك فريق الصفوة على هذا الرقم.": T(
        "✅ Thank you, the Al-Safwa team will contact you at this number.",
        "✅ متشکریم، تیم الصفوه با این شماره با شما تماس می‌گیرد.",
        "✅ Gracias, el equipo de Al-Safwa te contactará en este número.",
        "✅ Спасибо, команда Al-Safwa свяжется с вами по этому номеру."),
    "⚠️ اكتب الرقم مع كود الدولة ويبدأ بعلامة + ، مثال: ‎+201001234567\nأو اضغط زر «📱 مشاركة رقمي» بالأسفل.": T(
        "⚠️ Type the number with the country code, starting with +, e.g. ‎+201001234567\nor tap “📱 Share my number” below.",
        "⚠️ شماره را با کد کشور و با علامت + بنویسید، مثال: ‎+201001234567\nیا دکمه «📱 اشتراک‌گذاری شماره من» را در پایین بزنید.",
        "⚠️ Escribe el número con el código de país, empezando por +, por ejemplo: ‎+201001234567\no pulsa «📱 Compartir mi número» abajo.",
        "⚠️ Напишите номер с кодом страны, начиная с +, например: ‎+201001234567\nили нажмите «📱 Поделиться номером» ниже."),
    # الرقم والتجربة
    "📱 لتفعيل التجربة المجانية، اضغط زر «📱 مشاركة رقمي» بالأسفل للتحقق من رقمك.\nكل رقم موبايل له تجربة مجانية واحدة فقط.": T(
        "📱 To activate the free trial, tap “📱 Share my number” below to verify your number.\nEach phone number gets one free trial only.",
        "📱 برای فعال‌سازی دوره آزمایشی رایگان، دکمه «📱 اشتراک‌گذاری شماره من» را در پایین بزنید تا شماره شما تأیید شود.\nهر شماره موبایل فقط یک دوره آزمایشی رایگان دارد.",
        "📱 Para activar la prueba gratuita, pulsa «📱 Compartir mi número» abajo para verificar tu número.\nCada número de teléfono tiene una sola prueba gratuita.",
        "📱 Чтобы активировать бесплатный пробный период, нажмите «📱 Поделиться номером» ниже для проверки номера.\nНа один номер — только один пробный период."),
    "✅ تم التحقق من رقمك.": T("✅ Your number has been verified.", "✅ شماره شما تأیید شد.", "✅ Tu número ha sido verificado.",
                               "✅ Ваш номер подтверждён."),
    "⚠️ من فضلك شارك رقمك أنت من زر «📱 مشاركة رقمي».": T(
        "⚠️ Please share your own number using “📱 Share my number”.",
        "⚠️ لطفاً شماره خودتان را با دکمه «📱 اشتراک‌گذاری شماره من» ارسال کنید.",
        "⚠️ Por favor, comparte tu propio número con «📱 Compartir mi número».",
        "⚠️ Пожалуйста, отправьте свой номер кнопкой «📱 Поделиться номером»."),
    "⚠️ تعذّر قراءة الرقم، حاول مرة أخرى.": T("⚠️ Couldn't read the number, please try again.", "⚠️ خواندن شماره ممکن نشد، دوباره تلاش کنید.",
                                             "⚠️ No se pudo leer el número, inténtalo de nuevo.", "⚠️ Не удалось прочитать номер, попробуйте ещё раз."),
    "🙏 هذا الرقم استُخدم في تجربة مجانية من قبل.": T("🙏 This number has already been used for a free trial.",
                                                     "🙏 این شماره قبلاً برای دوره آزمایشی رایگان استفاده شده است.",
                                                     "🙏 Este número ya se usó para una prueba gratuita.",
                                                     "🙏 Этот номер уже использовался для пробного периода."),
    "يمكنك الاشتراك بباقات التوصيات من «💳 اشترك الآن».": T("You can subscribe from “💳 Subscribe now”.",
                                                          "می‌توانید از «💳 اکنون مشترک شوید» اشتراک بگیرید.",
                                                          "Puedes suscribirte desde «💳 Suscríbete ahora».",
                                                          "Оформить подписку можно через «💳 Подписаться»."),
    "اشتراكك نشط بالفعل ✅": T("Your subscription is already active ✅", "اشتراک شما از قبل فعال است ✅",
                               "Tu suscripción ya está activa ✅", "Ваша подписка уже активна ✅"),
    "لقد استخدمت التجربة المجانية من قبل 🙏\nإذا رغبت في الاستمرار معنا اضغط «💳 اشترك الآن».": T(
        "You have already used the free trial 🙏\nIf you'd like to continue with us, tap “💳 Subscribe now”.",
        "شما قبلاً از دوره آزمایشی رایگان استفاده کرده‌اید 🙏\nاگر مایلید با ما ادامه دهید «💳 اکنون مشترک شوید» را بزنید.",
        "Ya usaste la prueba gratuita 🙏\nSi quieres continuar con nosotros, pulsa «💳 Suscríbete ahora».",
        "Вы уже использовали пробный период 🙏\nЕсли хотите продолжить, нажмите «💳 Подписаться»."),
    "لتفعيل التجربة المجانية يجب التحقق من رقم الموبايل أولًا.": T(
        "To activate the free trial, your phone number must be verified first.",
        "برای فعال‌سازی دوره آزمایشی رایگان ابتدا باید شماره موبایل تأیید شود.",
        "Para activar la prueba gratuita, primero hay que verificar tu número de teléfono.",
        "Для активации пробного периода сначала нужно подтвердить номер телефона."),
    "تجربتك المجانية مفعّلة تلقائيًا ✅": T("Your free trial is activated automatically ✅", "دوره آزمایشی رایگان شما به طور خودکار فعال است ✅",
                                         "Tu prueba gratuita se activa automáticamente ✅", "Ваш пробный период активирован автоматически ✅"),
    # القايمة العامة
    "اختر من القائمة:": T("Choose from the menu:", "از منو انتخاب کنید:", "Elige en el menú:", "Выберите в меню:"),
    "اختر من القائمة.": T("Choose from the menu.", "از منو انتخاب کنید.", "Elige en el menú.", "Выберите в меню."),
    "تم الإلغاء، ولم يُفعَّل أي شيء.": T("Cancelled — nothing was activated.", "لغو شد و چیزی فعال نشد.",
                                       "Cancelado: no se activó nada.", "Отменено — ничего не активировано."),
    "تم إلغاء هذه الخدمة.": T("This service has been discontinued.", "این سرویس لغو شده است.", "Este servicio se ha cancelado.",
                               "Эта услуга больше не доступна."),
    "طلب غير صحيح.": T("Invalid request.", "درخواست نامعتبر است.", "Solicitud no válida.", "Неверный запрос."),
    "أهلًا بك في الصفوة 👑\nستصلك التوصيات هنا فور صدورها. اختر من القائمة:": T(
        "Welcome to Al-Safwa 👑\nYou will receive signals here as soon as they are issued. Choose from the menu:",
        "به الصفوه خوش آمدید 👑\nتوصیه‌ها به محض انتشار همین‌جا برای شما ارسال می‌شود. از منو انتخاب کنید:",
        "Bienvenido a Al-Safwa 👑\nRecibirás las señales aquí en cuanto se publiquen. Elige en el menú:",
        "Добро пожаловать в Al-Safwa 👑\nСигналы будут приходить сюда сразу после публикации. Выберите в меню:"),
    # نظرة قبل الافتتاح
    "تُنشر يوميًا قبل افتتاح السوق الأمريكي.": T("Published daily before the US market opens.",
                                               "هر روز پیش از بازگشایی بازار آمریکا منتشر می‌شود.",
                                               "Se publica cada día antes de la apertura del mercado de EE. UU.",
                                               "Публикуется ежедневно перед открытием рынка США."),
    "ℹ️ هذه آخر نظرة منشورة، وستُنشر نظرة اليوم قبل افتتاح السوق.\n\n": T(
        "ℹ️ This is the latest published view; today's view will be published before the market opens.\n\n",
        "ℹ️ این آخرین نگاه منتشرشده است و نگاه امروز پیش از بازگشایی بازار منتشر می‌شود.\n\n",
        "ℹ️ Esta es la última visión publicada; la de hoy se publicará antes de la apertura del mercado.\n\n",
        "ℹ️ Это последний опубликованный обзор; сегодняшний выйдет перед открытием рынка.\n\n"),
    "☀️ الصفوة | نظرة قبل افتتاح السوق الأمريكي": T("☀️ Al-Safwa | US pre-market view", "☀️ الصفوه | نگاه پیش از بازگشایی بازار آمریکا",
                                                   "☀️ Al-Safwa | Visión previa a la apertura de EE. UU.",
                                                   "☀️ Al-Safwa | Обзор перед открытием рынка США"),
    "📈 المؤشرات قبل الافتتاح": T("📈 Indices before the open", "📈 شاخص‌ها پیش از بازگشایی", "📈 Índices antes de la apertura",
                                 "📈 Индексы до открытия"),
    "(الشركات الصغيرة)": T("(small caps)", "(شرکت‌های کوچک)", "(pequeña capitalización)", "(малая капитализация)"),
    "📏 مستويات SPY المهمة": T("📏 Key SPY levels", "📏 سطوح مهم SPY", "📏 Niveles clave de SPY", "📏 Ключевые уровни SPY"),
    "📊 نتيجة أمس": T("📊 Yesterday's result", "📊 نتیجه دیروز", "📊 Resultado de ayer", "📊 Итог вчера"),
    # النتايج
    "التوصيات الخاصة متاحة للمشتركين النشطين فقط.": T("Private signals are available to active subscribers only.",
                                                    "توصیه‌های اختصاصی فقط برای مشترکان فعال در دسترس است.",
                                                    "Las señales privadas solo están disponibles para suscriptores activos.",
                                                    "Персональные сигналы доступны только активным подписчикам."),
    "لا توجد توصيات على حسابك هذا الشهر حتى الآن.": T("There are no signals on your account this month yet.",
                                                    "هنوز در این ماه توصیه‌ای در حساب شما نیست.",
                                                    "Aún no hay señales en tu cuenta este mes.",
                                                    "В этом месяце на вашем аккаунте пока нет сигналов."),
    "لا توجد توصيات مستلمة على حسابك حتى الآن.": T("You haven't received any signals yet.", "هنوز توصیه‌ای دریافت نکرده‌اید.",
                                                 "Aún no has recibido señales.", "Вы ещё не получили ни одного сигнала."),
    "📊 التوصيات التي وصلتك خلال التجربة، وهذه نتيجتها:": T("📊 The signals you received during the trial, and their results:",
        "📊 توصیه‌هایی که در دوره آزمایشی دریافت کردید و نتایج آن‌ها:",
        "📊 Las señales que recibiste durante la prueba y sus resultados:",
        "📊 Сигналы, которые вы получили за пробный период, и их результаты:"),
    "🎁 هل تريد تمديد تجربتك المجانية؟ اضغط على الزر أدناه للتواصل معنا مباشرة.": T(
        "🎁 Would you like to extend your free trial? Tap the button below to contact us directly.",
        "🎁 می‌خواهید دوره آزمایشی رایگان خود را تمدید کنید؟ برای تماس مستقیم با ما روی دکمه زیر بزنید.",
        "🎁 ¿Quieres extender tu prueba gratuita? Pulsa el botón de abajo para contactarnos directamente.",
        "🎁 Хотите продлить бесплатный пробный период? Нажмите кнопку ниже, чтобы связаться с нами напрямую."),
    "💬 طلب تمديد التجربة": T("💬 Request a trial extension", "💬 درخواست تمدید دوره آزمایشی", "💬 Solicitar extensión de la prueba", "💬 Запросить продление пробного периода"),
    "• كل الأيام كانت رابحة:": T("• Every day was profitable:", "• همه روزها سودده بودند:", "• Todos los días fueron rentables:", "• Все дни были прибыльными:"),
    "• نتيجة كل يوم:": T("• Result of each day:", "• نتیجه هر روز:", "• Resultado de cada día:", "• Результат каждого дня:"),
    "📊 حصاد تجربتك معنا:": T("📊 Your trial results with us:", "📊 نتایج دوره آزمایشی شما با ما:",
                             "📊 Resultados de tu prueba con nosotros:", "📊 Итоги вашего пробного периода:"),
    "إجمالي العائد: ": T("Total return: ", "مجموع بازده: ", "Rentabilidad total: ", "Общая доходность: "),
    "متوسط العائد: ": T("Average return: ", "میانگین بازده: ", "Rentabilidad media: ", "Средняя доходность: "),
    " — الهدف الرابع": T(" — Target 4", " — هدف چهارم", " — objetivo 4", " — цель 4"),
    " — الهدف الثالث": T(" — Target 3", " — هدف سوم", " — objetivo 3", " — цель 3"),
    " — الهدف الثاني": T(" — Target 2", " — هدف دوم", " — objetivo 2", " — цель 2"),
    " — الهدف الأول": T(" — Target 1", " — هدف اول", " — objetivo 1", " — цель 1"),
    " — وقف خسارة": T(" — Stop loss", " — حد ضرر", " — stop loss", " — стоп-лосс"),
    " — تم إغلاقها نهاية اليوم دون هدف أو وقف": T(" — closed at the end of the day without a target or stop",
                                               " — در پایان روز بدون هدف یا حد ضرر بسته شد",
                                               " — cerrada al final del día sin objetivo ni stop",
                                               " — закрыт в конце дня без цели и стопа"),
    " — ملغية لعدم تفعيل سعر الشراء": T(" — cancelled, entry price not reached", " — لغو شد، قیمت خرید فعال نشد",
                                        " — cancelada, no se alcanzó el precio de compra", " — отменён, цена покупки не достигнута"),
    " — لم تصل إلى هدف أو وقف بعد": T(" — no target or stop yet", " — هنوز به هدف یا حد ضرر نرسیده",
                                      " — aún sin objetivo ni stop", " — пока без цели и стопа"),
    "📊 حصاد بعض توصيات بوت الصفوة للسوق الأمريكي\n\n": T("📊 Some recent Al-Safwa US market signal results\n\n",
                                                        "📊 نتایج برخی از توصیه‌های ربات الصفوه برای بازار آمریکا\n\n",
                                                        "📊 Resultados de algunas señales de Al-Safwa para el mercado de EE. UU.\n\n",
                                                        "📊 Итоги некоторых сигналов Al-Safwa по рынку США\n\n"),
    # توصياتي اليوم
    "🟢 مفتوحة الآن:\n": T("🟢 Open now:\n", "🟢 باز در حال حاضر:\n", "🟢 Abiertas ahora:\n", "🟢 Открыты сейчас:\n"),
    "✅ انتهت:\n": T("✅ Closed:\n", "✅ بسته‌شده:\n", "✅ Cerradas:\n", "✅ Закрыты:\n"),
    "اضغط على أي سهم لعرض التوصية كاملة 👇": T("Tap any stock to see the full signal 👇", "برای دیدن توصیه کامل روی هر سهم بزنید 👇",
                                              "Pulsa cualquier acción para ver la señal completa 👇",
                                              "Нажмите на акцию, чтобы увидеть сигнал полностью 👇"),
    " — 🎯 حقق الهدف الأول (": T(" — 🎯 reached Target 1 (", " — 🎯 به هدف اول رسید (", " — 🎯 alcanzó el objetivo 1 (",
                                " — 🎯 достигнута цель 1 ("),
    "%)\n     الباقي: هدف ": T("%)\n     Remaining: target ", "%)\n     باقی‌مانده: هدف ", "%)\n     Resto: objetivo ",
                            "%)\n     Остаток: цель "),
    " — 🎯 حقق الهدف الأول\n     الباقي: هدف ": T(" — 🎯 reached Target 1\n     Remaining: target ",
                                                " — 🎯 به هدف اول رسید\n     باقی‌مانده: هدف ",
                                                " — 🎯 alcanzó el objetivo 1\n     Resto: objetivo ",
                                                " — 🎯 достигнута цель 1\n     Остаток: цель "),
    " | الوقف ": T(" | stop ", " | حد ضرر ", " | stop ", " | стоп "),
    " | الوقف عند الشراء ": T(" | stop at entry ", " | حد ضرر روی قیمت خرید ", " | stop en el precio de compra ", " | стоп на цене покупки "),
    " ⏳ بانتظار التفعيل": T(" ⏳ waiting for activation", " ⏳ در انتظار فعال‌سازی", " ⏳ pendiente de activación", " ⏳ ожидает активации"),
    "⏸️ تداول السهم متوقف — الصفقة لا تزال مفتوحة": T("⏸️ Trading halted — the trade is still open",
                                                    "⏸️ معاملات سهم متوقف است — معامله هنوز باز است",
                                                    "⏸️ Cotización suspendida — la operación sigue abierta",
                                                    "⏸️ Торги приостановлены — сделка всё ещё открыта"),
    "🎉 انتهت تجربتك المجانية في بوت الصفوة.": T("🎉 Your free trial of Al-Safwa Bot has ended.",
                                                "🎉 دوره آزمایشی رایگان شما در ربات الصفوه به پایان رسید.",
                                                "🎉 Tu prueba gratuita de Al-Safwa Bot ha terminado.",
                                                "🎉 Ваш бесплатный пробный период в боте Al-Safwa закончился."),
    "شكرًا لتجربتك معنا! للاستمرار في استلام التوصيات فور صدورها، اشترك الآن:": T(
        "Thank you for trying us! To keep receiving signals as soon as they are issued, subscribe now:",
        "از اینکه ما را امتحان کردید سپاسگزاریم! برای ادامه دریافت توصیه‌ها به محض انتشار، همین حالا مشترک شوید:",
        "¡Gracias por probarnos! Para seguir recibiendo las recomendaciones en cuanto se publiquen, suscríbete ahora:",
        "Спасибо, что попробовали! Чтобы и дальше получать рекомендации сразу после выхода, оформите подписку:"),
    "↩️ أُغلقت على سعر الشراء بعد تعديل التوصية": T("↩️ Closed at the entry price after the signal was updated",
                                                  "↩️ پس از اصلاح توصیه روی قیمت خرید بسته شد",
                                                  "↩️ Cerrada en el precio de compra tras actualizar la recomendación",
                                                  "↩️ Закрыта по цене покупки после изменения рекомендации"),
    " — أُغلقت على سعر الشراء بعد تعديل التوصية (0.0%)": T(" — closed at the entry price after the signal was updated (0.0%)",
                                                        " — پس از اصلاح توصیه روی قیمت خرید بسته شد (0.0%)",
                                                        " — cerrada en el precio de compra tras actualizar la recomendación (0.0%)",
                                                        " — закрыта по цене покупки после изменения рекомендации (0.0%)"),
    "↩️ أُغلقت على سعر الشراء": T("↩️ Closed at the entry price", "↩️ روی قیمت خرید بسته شد",
                                 "↩️ Cerrada en el precio de compra", "↩️ Закрыта по цене покупки"),
    " | 📝 الخروج عند سعر الشراء": T(" | 📝 exit at the entry price", " | 📝 خروج روی قیمت خرید",
                                    " | 📝 salida en el precio de compra", " | 📝 выход по цене покупки"),
    "📝 تعديل: الخروج عند سعر الشراء": T("📝 Update: exit at the entry price", "📝 اصلاح: خروج روی قیمت خرید",
                                        "📝 Actualización: salida en el precio de compra", "📝 Изменение: выход по цене покупки"),
    " — ⏸️ تداول السهم متوقف": T(" — ⏸️ trading halted", " — ⏸️ معاملات متوقف", " — ⏸️ cotización suspendida", " — ⏸️ торги приостановлены"),
    " — تداول السهم متوقف": T(" — trading halted", " — معاملات متوقف", " — cotización suspendida", " — торги приостановлены"),
    " — شراء ": T(" — buy ", " — خرید ", " — compra ", " — покупка "),
    " | هدف ": T(" | target ", " | هدف ", " | objetivo ", " | цель "),
    " | وقف ": T(" | stop ", " | حد ضرر ", " | stop ", " | стоп "),
    "🏆 الهدف الرابع": T("🏆 Target 4", "🏆 هدف چهارم", "🏆 Objetivo 4", "🏆 Цель 4"),
    "🎯🎯🎯 الهدف الثالث": T("🎯🎯🎯 Target 3", "🎯🎯🎯 هدف سوم", "🎯🎯🎯 Objetivo 3", "🎯🎯🎯 Цель 3"),
    "🎯🎯 الهدف الثاني": T("🎯🎯 Target 2", "🎯🎯 هدف دوم", "🎯🎯 Objetivo 2", "🎯🎯 Цель 2"),
    "🎯 الهدف الأول ثم أُغلق الباقي": T("🎯 Target 1, then the rest closed", "🎯 هدف اول و سپس بستن باقی‌مانده",
                                      "🎯 Objetivo 1 y luego cierre del resto", "🎯 Цель 1, затем остаток закрыт"),
    "🎯 حققت الهدف الأول ثم أُغلقت الكمية المتبقية": T("🎯 Reached Target 1, then the remaining quantity was closed",
                                                    "🎯 به هدف اول رسید و سپس باقی‌مانده بسته شد",
                                                    "🎯 Alcanzó el objetivo 1 y luego se cerró la cantidad restante",
                                                    "🎯 Достигнута цель 1, затем остаток позиции закрыт"),
    "🔒 الهدف الأول ثم سعر الشراء": T("🔒 Target 1, then entry price", "🔒 هدف اول و سپس قیمت خرید", "🔒 Objetivo 1 y luego precio de compra",
                                     "🔒 Цель 1, затем цена покупки"),
    "⛔ وقف الخسارة": T("⛔ Stop loss", "⛔ حد ضرر", "⛔ Stop loss", "⛔ Стоп-лосс"),
    "🔔 أُغلقت نهاية اليوم": T("🔔 Closed at the end of the day", "🔔 در پایان روز بسته شد", "🔔 Cerrada al final del día", "🔔 Закрыт в конце дня"),
    "🚫 ملغية لعدم التفعيل": T("🚫 Cancelled, not activated", "🚫 لغو شد، فعال نشد", "🚫 Cancelada, no activada", "🚫 Отменён, не активирован"),
    # تفاصيل التوصية
    "هذه التوصية غير متاحة على حسابك.": T("This signal is not available on your account.", "این توصیه در حساب شما در دسترس نیست.",
                                         "Esta señal no está disponible en tu cuenta.", "Этот сигнал недоступен на вашем аккаунте."),
    "لم أجد هذه التوصية.": T("Signal not found.", "این توصیه پیدا نشد.", "No se encontró esta señal.", "Сигнал не найден."),
    "⏳ في انتظار التفعيل — لم ينزل السعر إلى سعر الشراء بعد": T("⏳ Waiting for activation — the price has not dropped to the entry price yet",
                                                               "⏳ در انتظار فعال‌سازی — قیمت هنوز به قیمت خرید نرسیده است",
                                                               "⏳ Pendiente de activación: el precio aún no bajó al precio de compra",
                                                               "⏳ Ожидает активации — цена ещё не опустилась до цены покупки"),
    "\n\n📌 الحالة الآن: ": T("\n\n📌 Current status: ", "\n\n📌 وضعیت فعلی: ", "\n\n📌 Estado actual: ", "\n\n📌 Текущий статус: "),
    "🟢 مفتوحة — لم تصل إلى هدف أو وقف بعد": T("🟢 Open — no target or stop yet", "🟢 باز — هنوز به هدف یا حد ضرر نرسیده",
                                              "🟢 Abierta: aún sin objetivo ni stop", "🟢 Открыт — пока без цели и стопа"),
    "🎯 حققت الهدف الأول": T("🎯 Reached Target 1", "🎯 به هدف اول رسید", "🎯 Alcanzó el objetivo 1", "🎯 Достигнута цель 1"),
    "🎯🎯 حققت الهدف الثاني": T("🎯🎯 Reached Target 2", "🎯🎯 به هدف دوم رسید", "🎯🎯 Alcanzó el objetivo 2", "🎯🎯 Достигнута цель 2"),
    "🎯🎯🎯 حققت الهدف الثالث": T("🎯🎯🎯 Reached Target 3", "🎯🎯🎯 به هدف سوم رسید", "🎯🎯🎯 Alcanzó el objetivo 3", "🎯🎯🎯 Достигнута цель 3"),
    "🏆 حققت الهدف الرابع": T("🏆 Reached Target 4", "🏆 به هدف چهارم رسید", "🏆 Alcanzó el objetivo 4", "🏆 Достигнута цель 4"),
    "🔒 حققت الهدف الأول ثم أُغلق الباقي على سعر الشراء": T("🔒 Reached Target 1, then the rest closed at the entry price",
                                                         "🔒 به هدف اول رسید و باقی‌مانده با قیمت خرید بسته شد",
                                                         "🔒 Alcanzó el objetivo 1 y el resto se cerró al precio de compra",
                                                         "🔒 Достигнута цель 1, остаток закрыт по цене покупки"),
    "⛔ ضربت وقف الخسارة": T("⛔ Hit the stop loss", "⛔ به حد ضرر رسید", "⛔ Tocó el stop loss", "⛔ Сработал стоп-лосс"),
    "🔔 تم إغلاقها نهاية اليوم دون هدف أو وقف": T("🔔 Closed at the end of the day without a target or stop",
                                               "🔔 در پایان روز بدون هدف یا حد ضرر بسته شد",
                                               "🔔 Cerrada al final del día sin objetivo ni stop",
                                               "🔔 Закрыт в конце дня без цели и стопа"),
    "🟢 تم تفعيلها — لم تصل إلى هدف أو وقف بعد": T("🟢 Activated — no target or stop yet", "🟢 فعال شد — هنوز به هدف یا حد ضرر نرسیده",
                                                 "🟢 Activada: aún sin objetivo ni stop", "🟢 Активирован — пока без цели и стопа"),
    "🚫 ملغية لعدم تفعيل سعر الشراء": T("🚫 Cancelled — entry price not reached", "🚫 لغو شد — قیمت خرید فعال نشد",
                                        "🚫 Cancelada: no se alcanzó el precio de compra", "🚫 Отменён — цена покупки не достигнута"),
    # المستوى
    "⚠️ مستوى المخاطرة: ": T("⚠️ Risk level: ", "⚠️ سطح ریسک: ", "⚠️ Nivel de riesgo: ", "⚠️ Уровень риска: "),
    "⚠️ مستوى التذبذب: ": T("⚠️ Volatility level: ", "⚠️ سطح نوسان: ", "⚠️ Nivel de volatilidad: ", "⚠️ Уровень волатильности: "),
    "منخفض": T("Low", "کم", "Bajo", "Низкий"), "مرتفع": T("High", "زیاد", "Alto", "Высокий"),
    "متوسط": T("Medium", "متوسط", "Medio", "Средний"),
    # أشهر وأيام
    **MONTHS, **DAYS,
}

# وصف البوت (قبل «ابدأ») والسطر القصير
DESCRIPTION = T(
    "👑 Al-Safwa | Real-time US stock signals\n\n🎯 Signals with an entry price, clear targets and a stop loss\n⚡ Instant alerts on activation, targets and stops\n☀️ A daily view before the US market opens\n🛡️ A volatility level with every signal and clear position management\n\n🎁 Free trial until 5 signals succeed\nTap “Start” and your free trial begins right away",
    "👑 الصفوه | توصیه‌های لحظه‌ای سهام آمریکا\n\n🎯 توصیه‌ها با قیمت خرید، اهداف مشخص و حد ضرر\n⚡ اعلان فوری هنگام فعال‌سازی، رسیدن به اهداف یا حد ضرر\n☀️ نگاه روزانه پیش از بازگشایی بازار آمریکا\n🛡️ سطح نوسان برای هر توصیه و مدیریت روشن معامله\n\n🎁 دوره آزمایشی رایگان تا ۵ توصیه موفق\n«شروع» را بزنید تا دوره آزمایشی رایگان شما فوراً آغاز شود",
    "👑 Al-Safwa | Señales en tiempo real de acciones de EE. UU.\n\n🎯 Señales con precio de compra, objetivos claros y stop loss\n⚡ Alertas al instante en la activación, los objetivos y el stop\n☀️ Una visión diaria antes de la apertura del mercado de EE. UU.\n🛡️ Nivel de volatilidad en cada señal y una gestión clara de la posición\n\n🎁 Prueba gratuita hasta 5 señales exitosas\nPulsa «Iniciar» y tu prueba gratuita empieza al momento",
    "👑 Al-Safwa | Сигналы по акциям США в реальном времени\n\n🎯 Сигналы с ценой покупки, понятными целями и стоп-лоссом\n⚡ Мгновенные уведомления об активации, целях и стопах\n☀️ Ежедневный обзор перед открытием рынка США\n🛡️ Уровень волатильности для каждого сигнала и понятное управление позицией\n\n🎁 Бесплатный пробный период до 5 успешных сигналов\nНажмите «Старт» — пробный период начнётся сразу")
SHORT_DESCRIPTION = T(
    "Real-time US stock signals with clear targets and a stop loss — try it free until 5 signals succeed",
    "توصیه‌های لحظه‌ای سهام آمریکا با اهداف مشخص و حد ضرر — تا ۵ توصیه موفق رایگان امتحان کنید",
    "Señales en tiempo real de acciones de EE. UU. con objetivos claros y stop loss: pruébalo gratis hasta 5 señales exitosas",
    "Сигналы по акциям США в реальном времени с целями и стоп-лоссом — бесплатно до 5 успешных сигналов")

import os as _os
_TLD = float(_os.getenv("TRIAL_LEN_DAYS", "7"))
if _TLD > 0:       # التجربة بالمدة: الوصف بيقول «أسبوع» بدل «٥ توصيات ناجحة»
    _n = f"{_TLD:g}"
    _wk = _TLD == 7
    _rep = {"en": [("Free trial until 5 signals succeed", "One-week free trial" if _wk else f"{_n}-day free trial"),
                   ("try it free until 5 signals succeed", "try it free for a week" if _wk else f"try it free for {_n} days")],
            "fa": [("دوره آزمایشی رایگان تا ۵ توصیه موفق", "دوره آزمایشی رایگان یک‌هفته‌ای" if _wk else f"دوره آزمایشی رایگان {_n} روزه"),
                   ("تا ۵ توصیه موفق رایگان امتحان کنید", "یک هفته رایگان امتحان کنید" if _wk else f"{_n} روز رایگان امتحان کنید")],
            "es": [("Prueba gratuita hasta 5 señales exitosas", "Prueba gratuita de una semana" if _wk else f"Prueba gratuita de {_n} días"),
                   ("pruébalo gratis hasta 5 señales exitosas", "pruébalo gratis una semana" if _wk else f"pruébalo gratis {_n} días")],
            "ru": [("Бесплатный пробный период до 5 успешных сигналов", "Бесплатный пробный период — неделя" if _wk else f"Бесплатный пробный период — {_n} дн."),
                   ("бесплатно до 5 успешных сигналов", "неделя бесплатно" if _wk else f"{_n} дн. бесплатно")]}
    for _lg, _pairs in _rep.items():
        for _a, _b in _pairs:
            DESCRIPTION[_lg] = DESCRIPTION[_lg].replace(_a, _b)
            SHORT_DESCRIPTION[_lg] = SHORT_DESCRIPTION[_lg].replace(_a, _b)

_PAT = [(re.compile(p, re.S if "(.*)" in p else 0), t) for p, t in PATTERNS]
_KEYS = sorted(PHRASES, key=len, reverse=True)
_PHR = re.compile("|".join(re.escape(k) for k in _KEYS))
_AR = re.compile(r"[؀-ۿ]")
_AR_ONLY = re.compile(r"[ةأإيكىؤ]")      # حروف عربية مش موجودة في الفارسي (للتأكد في الفارسي)
_SEG = re.compile(P0 + "(.*?)" + P1 + "|" + X0 + "(.*?)" + X1, re.S)


def lang_of(code):
    return SIG.lang_of(code)


def _phr(text, lang):
    return _PHR.sub(lambda m: PHRASES[m.group(0)][lang], text)


def _translate_free(text, lang):
    """ترجمة جزء من غير أنماط (للأجزاء اللي جوّه الأنماط، زي التاريخ أو العدد)."""
    out = text
    for rx, t in _PAT[-4:]:                      # الأعداد
        out = rx.sub(lambda m: _fill(t[lang], m, lang, protect=False), out)
    return _phr(out, lang)


def _fill(tmpl, m, lang, protect=True):
    out = tmpl
    for i, g in enumerate(m.groups(), 1):
        g = g or ""
        if f"{{X{i}}}" in out:
            out = out.replace(f"{{X{i}}}", X0 + g + X1)
        if f"{{T{i}}}" in out:
            out = out.replace(f"{{T{i}}}", _translate_free(g, lang))
        if f"{{M{i}}}" in out:
            mm = MONTHS.get(g, {}).get(lang, g)
            out = out.replace(f"{{M{i}}}", MONTHS_NOM.get(lang, {}).get(mm, mm) if "{2}" in out and i == 1 else mm)
        if f"{{D{i}}}" in out:
            out = out.replace(f"{{D{i}}}", DAYS.get(g, {}).get(lang, g))
        out = out.replace(f"{{{i}}}", g)
    rm = re.search(r"\{RU:([^,}]+),([^,}]+),([^}]+)\}", out)
    if rm:
        n = int(m.group(1)) if m.group(1).isdigit() else 5
        form = rm.group(1) if n % 10 == 1 and n % 100 != 11 else (
            rm.group(2) if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else rm.group(3))
        out = out[:rm.start()] + form + out[rm.end():]
    return (P0 + out + P1) if protect else out


def _outside(text, fn):
    """fn على الأجزاء اللي لسه ما اتترجمتش بس."""
    parts, pos = [], 0
    for m in _SEG.finditer(text):
        parts.append(fn(text[pos:m.start()]))
        parts.append(m.group(0))
        pos = m.end()
    parts.append(fn(text[pos:]))
    return "".join(parts)


def translate(text, lang):
    """النص بلغة lang، أو None لو فضل كلام عربي ما اترجمش."""
    if not text or not lang or not _AR.search(text):
        return text
    out = SIG.localize_raw(text, lang, P0, P1)               # جمل التوصيات الأول (فيها أرقام زي «آخر 30 يوم»)
    for rx, t in _PAT:
        out = _outside(out, lambda s, rx=rx, t=t: rx.sub(lambda m: _fill(t[lang], m, lang), s))
    out = _outside(out, lambda s: _phr(s, lang))
    check = re.sub(X0 + ".*?" + X1, "", out, flags=re.S)        # الكلام اللي جوّه رسالة الإدارة ما بيتفحصش
    bad = _AR_ONLY.search(check) if lang == "fa" else _AR.search(check)
    if bad:
        LOG.warning("ui translation incomplete (%s): %s", lang, check[max(0, bad.start() - 40):bad.start() + 60].replace("\n", " | "))
        return None
    return re.sub("[" + P0 + P1 + X0 + X1 + "]", "", out)


def translate_kb(kb, lang):
    """أزرار inline أو keyboard عادي."""
    if not kb or not lang:
        return kb
    rows = []
    for row in kb:
        new = []
        for b in row:
            if isinstance(b, dict) and b.get("text"):
                b = dict(b)
                b["text"] = translate(b["text"], lang) or b["text"]
            new.append(b)
        rows.append(new)
    return rows


def commands(cmds, lang):
    return [{**c, "description": PHRASES.get(c["description"], {}).get(lang, c["description"])} for c in cmds]


def _u16(t):
    return len(t.encode("utf-16-le")) // 2


def remap_entities(orig, new, ents, lang):
    """التنسيق (شطب/عريض) بيتحسب بالمكان في النص، فبنلاقي كل جزء متنسق في النص المترجم."""
    b = orig.encode("utf-16-le")
    out, start = [], 0
    for e in sorted(ents, key=lambda e: e["offset"]):
        piece = b[e["offset"] * 2:(e["offset"] + e["length"]) * 2].decode("utf-16-le")
        tp = _translate_free(piece, lang)
        i = new.find(tp, start)
        if i < 0:
            continue                      # من غير تنسيق أحسن من تنسيق في المكان الغلط
        out.append({**e, "offset": _u16(new[:i]), "length": _u16(tp)})
        start = i + len(tp)
    return out


# ---------- لغة كل عميل ----------
class Localizer:
    def __init__(self, admins, session_factory, info_model, ttl=600):
        self.admins, self.Session, self.Info, self.ttl = set(admins), session_factory, info_model, ttl
        self.cache = {}

    def remember(self, chat_id, code):
        self.cache[int(chat_id)] = (time.time(), code)

    def lang(self, chat_id):
        try:
            cid = int(chat_id)
        except (TypeError, ValueError):
            return None
        if cid in self.admins:
            return None
        hit = self.cache.get(cid)
        if hit and time.time() - hit[0] < self.ttl:
            return lang_of(hit[1])
        code = None
        try:
            with self.Session() as db:
                ci = db.get(self.Info, cid)
                code = ci.lang if ci else None
        except Exception:
            LOG.exception("language lookup failed")
        self.remember(cid, code)
        return lang_of(code)

    def text(self, chat_id, text):
        lang = self.lang(chat_id)
        if not lang:
            return text
        return translate(text, lang) or text

    def message(self, chat_id, text, kb=None, entities=None):
        """(النص، الأزرار، التنسيق) بلغة العميل؛ لو الترجمة ناقصة بيرجع زي ما هو."""
        lang = self.lang(chat_id)
        if not lang:
            return text, kb, entities
        new = translate(text, lang)
        if new is None or new == text:
            return text, translate_kb(kb, lang), entities
        if entities:
            entities = remap_entities(text, new, entities, lang)
        return new, translate_kb(kb, lang), entities

    def kb(self, chat_id, kb):
        lang = self.lang(chat_id)
        return translate_kb(kb, lang) if lang else kb
