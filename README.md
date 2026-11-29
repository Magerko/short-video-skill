# short-video

Скилл для Claude Code: анализ и подготовка коротких вертикальных роликов под TikTok, Instagram Reels и YouTube Shorts.
Русский и английский. Один скилл с шестью режимами, скрипты на Python 3.10+ без внешних зависимостей и без сети.

Идея родилась из набора скиллов [Jakeschincariol/instagram-agent-skill](https://github.com/Jakeschincariol/instagram-agent-skill) (MIT); код и тексты оттуда не заимствованы.

## Чем отличается

- Русский полностью: слоги, числа («12K», «3,5 млн», «12 000 ₽»), аббревиатуры, кириллические имена в проверке конкретики.
- Нет сводных баллов и прогнозов. Скрипт говорит, что нашёл, почему это может быть проблемой, и на каких данных.
- Каждый факт о платформе лежит в `skills/short-video/data/platforms.json` вместе со статусом (`official`, `unconfirmed`, `derived`), датой проверки и ссылкой на источник;
  дата самого источника указана там, где она известна. Нет подтверждённого значения: пишется «официально не указано». Проверено больше 120 дней назад: помечается «УСТАРЕЛО».
- Гипотезы проверяются на ваших данных: ранговая корреляция Спирмена с перестановочным p-значением и поправкой Холма. Мало роликов: честно «данных мало» (при n < 12 корреляции не считаются вообще).
- Три платформы, считаются раздельно. Стиль не навязывается: правила автора берутся из вашего `profile.md`.

## Режимы

| Режим | Скрипт | Что делает |
|---|---|---|
| audit | `scripts/audit.py` | кратность к медиане остальных роликов, доли, связь метрик с просмотрами, диагноз по ролику относительно собственных медиан |
| niche | `scripts/niche.py` | ролики чужих аккаунтов: кратность к медиане аккаунта, форма хука, верхняя и нижняя трети |
| script | `scripts/script_check.py` | хронометраж по слогам (диапазон), замечания с причинами, калибровка темпа по расшифровкам |
| frame | `scripts/safezone.py` | перекрытие блока зонами интерфейса на 1080×1920, PNG-разметка, наложение на кадр через ffmpeg |
| caption | `scripts/caption.py` | длина подписи, хэштеги, видимая часть по данным платформ |
| collect | `references/collect.md` | как собрать данные: экспорт, скриншоты, ручная таблица; браузер только для своего кабинета и только с предупреждением |

## Установка

```
git clone https://github.com/Magerko/short-video-skill
cp -r short-video-skill/skills/short-video ~/.claude/skills/short-video
```

(или в `.claude/skills/` проекта). Нужен Python 3.10+. `ffmpeg` нужен только для `safezone.py --frame`.

## Быстрый старт

Из корня клона:

```
cd short-video-skill
python skills/short-video/scripts/audit.py examples/synthetic_stats.tsv --as-of 2026-11-29
python skills/short-video/scripts/niche.py examples/synthetic_niche.tsv
python skills/short-video/scripts/script_check.py examples/script_ru.txt
python skills/short-video/scripts/caption.py examples/caption.txt --platform tiktok
```

После установки в `~/.claude/skills` те же скрипты лежат в `~/.claude/skills/short-video/scripts/`; свои файлы и профиль указывайте полными путями
(`--profile /полный/путь/profile.md`). У каждого скрипта есть `--json`; ошибки печатаются как «Ошибка: …» с кодом возврата 2.

## Приватность данных

`.gitignore` исключает типичные форматы данных пользователя (таблицы, архивы, изображения, видео, JSON, текстовые файлы, `profile.md`, `.env`),
а в разрешённый список входят только синтетические примеры и данные скилла. Это страховка, а не гарантия: перед коммитом смотрите `git status`.
Папка `examples/` содержит только синтетические данные.

## Проверка

```
python -m unittest discover -s tests
```

CI запускает тесты на Python 3.10 и 3.13, Ubuntu и Windows.

## Как откалиброван хронометраж

Темп речи по умолчанию (6,4 слога/с) откалиброван на русской речи одного диктора; на отложенных дублях медианная ошибка длительности около 7 %.
Для своего голоса и для английского запускайте `script_check.py --calibrate`. Подробности и ограничения: `skills/short-video/references/script.md`.

## Ограничения

- Корреляция не причина; доли «на просмотр» зависят от самих просмотров.
- Форма хука определяется по словам-маркерам и грубо; доля «не распознано» печатается.
- Данные платформ меняются; всё старше 120 дней перепроверяйте по ссылкам в `platforms.json`. Числа безопасных зон официальны только для рекламы.
- Скрипты ничего не скачивают и не обращаются к сети. Условия платформ ограничивают автоматический сбор данных; скилл его не делает.

## English

A single Claude Code skill for analysing and preparing short vertical videos (TikTok, Instagram Reels, YouTube Shorts), Russian and English.
Standard library only, offline, Python 3.10+. Six modes: `audit` (your own stats: ratios to your own median, Spearman with a permutation p and Holm correction,
"not enough data" below 12 videos), `niche` (captured videos from other accounts, hook forms), `script` (syllable-based timing as a range, remarks with reasons,
calibration from word-level Whisper transcripts), `frame` (safe-zone overlap on 1080x1920, PNG overlay, ffmpeg frame overlay), `caption` (length, hashtags, visible part),
`collect` (how to gather data without scraping). No scores and no predictions; every platform fact in `skills/short-video/data/platforms.json` carries a status, a check date and
a source URL (the source's own date where known), and anything older than 120 days is flagged. Safe-zone numbers are official for ads only.
The idea came from Jakeschincariol/instagram-agent-skill (MIT); no code or text was copied.
Install: `git clone https://github.com/Magerko/short-video-skill`, then copy `skills/short-video` to `~/.claude/skills/`. Tests: `python -m unittest discover -s tests`. Licence: MIT.
