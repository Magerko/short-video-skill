# short-video

**Проверяет сценарий, кадр и подпись до публикации и честно разбирает статистику после.**
TikTok, Instagram Reels, YouTube Shorts. Понимает русский. Без баллов виральности.

[![tests](https://github.com/Magerko/short-video-skill/actions/workflows/tests.yml/badge.svg)](https://github.com/Magerko/short-video-skill/actions/workflows/tests.yml)
· скилл для Claude Code · Python 3.10+ без зависимостей и без сети · MIT · [English](#english)

## Что вы получите

| Вопрос | Ответ скилла |
|---|---|
| Сколько займёт этот сценарий? | Хронометраж до съёмки, диапазоном, по слогам русской речи |
| Что не так с началом? | Конкретное замечание с причиной, а не «хук 82/100» |
| Не закроют ли текст кнопки? | Разметка интерфейса прямо на вашем кадре |
| Почему ролик набрал больше других? | Сравнение с вашей же медианой и проверка, не случайна ли связь. Причину не выдумывает |
| Что работает в нише? | Чужие ролики относительно медианы их же аккаунтов |
| Правда, что нужно 5 хэштегов? | Что подтверждено площадкой, что нет, с датой проверки |

## Как это выглядит

Примеры ниже — настоящий вывод скриптов на выдуманных данных. Длинный вывод сокращён.

### Сценарий

> Всем привет! Сегодня я расскажу вам об одной очень интересной вещи, о которой мало кто знает.
> Я подключил внешнюю видеокарту за 25 000 рублей к старому ноутбуку. Игра пошла в 2 раза быстрее.

```
Оценка длительности: 9,5–12,9 с
  0:00,0  «Всем привет!»
  0:00,6  «Сегодня я расскажу вам об одной очень интересной вещи, о которой мало кто знает.»
  0:05,2  «Я подключил внешнюю видеокарту за 25 000 рублей к старому ноутбуку.»
  0:09,5  «Игра пошла в 2 раза быстрее.»

  [хук] начало с приветствия или «в этом видео» отодвигает суть.
  [хук] в первом предложении не нашлось числа, имени или названия.
```

До сути зритель ждёт пять секунд. Переписываем:

> Я ускорил старый ноутбук в 2 раза. Внешняя видеокарта за 25 000 рублей подключается одним проводом.

```
Оценка длительности: 5,3–7,1 с
Замечаний нет.
```

### Кадр

![Слева заголовок попал под интерфейс TikTok, справа он в свободной зоне](docs/frame-zones.png)

```
слева:   «заголовок»: перекрывает нижнюю зону, 100 % площади блока
справа:  «заголовок»: заданные зоны не перекрывает
```

Площадки публикуют такие зоны только для рекламы. Для обычных роликов это ориентир, и скрипт об этом пишет.

### Статистика

```
репосты на просмотр                     n=26  ρ=-0,43  p=0,028  p(Холм)=0,304  → не подтверждена после поправки
подписки на просмотр                    n=26  ρ=-0,38  p=0,064  p(Холм)=0,644  → не подтверждена после поправки
среднее время просмотра / длительность  n=26  ρ=0,36   p=0,071  p(Холм)=0,644  → не подтверждена после поправки
```

Первая строка выглядит открытием: p меньше 0,05. Но проверено одиннадцать метрик, и одна из них легко «сработает» случайно.
Скрипт делает поправку на число проверок и не даёт принять совпадение за правило.

## Для кого

- Авторы, которые пишут сценарии и хотят проверить их до съёмки.
- SMM-специалисты и монтажёры, которые ведут несколько аккаунтов.

Не подойдёт, если нужны прогноз просмотров, автосбор статистики или кнопка «сделай вирусное».
Связи метрик с просмотрами считаются от 12 роликов на площадке.

## Установка

```
git clone https://github.com/Magerko/short-video-skill
mkdir -p ~/.claude/skills
cp -r short-video-skill/skills/short-video ~/.claude/skills/short-video
```

Нужны Claude Code и Python 3.10+. `ffmpeg` нужен только для разметки на кадре из видео.

Дальше обычными словами в Claude Code:

- «Проверь сценарий: сколько он займёт и что с хуком»
- «Посмотри, не закроет ли интерфейс TikTok заголовок в этом видео»
- «Разбери статистику моих роликов из этой таблицы»

Как собрать таблицу: [collect.md](skills/short-video/references/collect.md).

## Режимы

| Режим | Что делает | Подробно |
|---|---|---|
| `script` | хронометраж, замечания к хуку и тексту, калибровка темпа | [script.md](skills/short-video/references/script.md) |
| `frame` | перекрытие блоков зонами интерфейса, разметка на кадре | [frame.md](skills/short-video/references/frame.md) |
| `caption` | длина подписи, хэштеги, видимая часть | [caption.md](skills/short-video/references/caption.md) |
| `audit` | ваши ролики: кратность к медиане, доли, связи метрик | [audit.md](skills/short-video/references/audit.md) |
| `niche` | чужие ролики: кратность к медиане аккаунта, формы хуков | [niche.md](skills/short-video/references/niche.md) |
| `collect` | как получить данные: экспорт, скриншоты, ручная таблица | [collect.md](skills/short-video/references/collect.md) |

Расхожие советы и что из них подтверждено: [myths.md](skills/short-video/references/myths.md).

<details>
<summary>Запуск скриптов без Claude Code</summary>

Из корня клона:

```
python skills/short-video/scripts/script_check.py examples/script_ru.txt
python skills/short-video/scripts/safezone.py --platform tiktok --box 80,1500,920,200
python skills/short-video/scripts/caption.py examples/caption.txt --platform tiktok
python skills/short-video/scripts/audit.py examples/synthetic_stats.tsv --as-of 2026-11-29
python skills/short-video/scripts/niche.py examples/synthetic_niche.tsv
```

У каждого скрипта есть `--json`. Ошибки печатаются как «Ошибка: …» с кодом возврата 2.
Профиль автора: `--profile /полный/путь/profile.md` (пример: `examples/profile.example.md`).

</details>

## Насколько этому можно верить

- **Хронометраж.** Темп по умолчанию (6,4 слога/с) откалиброван на русской речи одного диктора; на дублях, не участвовавших в калибровке, медианная ошибка около 7 %.
  Для своего голоса и для английского запустите `script_check.py --calibrate`.
- **Статистика.** Ранговая корреляция Спирмена, перестановочное p, поправка Холма. Связь — не причина; доли «на просмотр» зависят от самих просмотров.
- **Факты о площадках** лежат в [platforms.json](skills/short-video/data/platforms.json) со статусом, датой проверки и ссылкой там, где есть источник.
  Нет подтверждения — «официально не указано». Проверено больше 120 дней назад — «УСТАРЕЛО».
- **Форма хука** определяется по словам-маркерам и грубо; доля нераспознанных печатается.
- **Замечания к тексту** — места для проверки. Бывают и лишние, решает автор.

## Приватность

Скрипты работают без сети. `.gitignore` отсекает таблицы, скриншоты, видео и профиль, но это страховка: перед коммитом смотрите `git status`.
В `examples/` только синтетические данные.

## Тесты

```
python -m unittest discover -s tests
```

CI: Python 3.10 и 3.13, Ubuntu и Windows.

## Откуда идея

Из набора [Jakeschincariol/instagram-agent-skill](https://github.com/Jakeschincariol/instagram-agent-skill) (MIT). Код и тексты оттуда не заимствованы.

## English

**Checks your script, frame and caption before you post, and reads your stats honestly afterwards.**
TikTok, Instagram Reels, YouTube Shorts; Russian and English. A Claude Code skill: standard library only, offline, Python 3.10+. No virality scores, no predictions.

- `script`: syllable-based timing as a range, remarks with reasons, calibration from word-level Whisper transcripts. The default pace is tuned to one Russian speaker; calibrate for English.
- `frame`: overlap of your text with platform UI zones, drawn on your own frame. Zone numbers are official for ads only.
- `caption`: length, hashtags, visible part.
- `audit`: your videos against your own median; Spearman with a permutation p and Holm correction, skipped below 12 videos.
- `niche`: other accounts' videos against their own medians, hook forms.
- `collect`: how to gather data by export, screenshots or by hand.

Every platform fact carries a status, a check date and, where one exists, a source URL; anything older than 120 days is flagged. Script output is in Russian.

Install: clone the repo and copy `skills/short-video` to `~/.claude/skills/`. Tests: `python -m unittest discover -s tests`. MIT.
The idea came from Jakeschincariol/instagram-agent-skill (MIT); no code or text was copied.
