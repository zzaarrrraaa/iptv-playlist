# IPTV
В IPTV-плеере выберите M3U по ссылке и вставьте

https://raw.githubusercontent.com/zzaarrrraaa/iptv-playlist/main/playlist.m3u

- playlist.m3u содержит HTTPS-потоки для iPhone и ТВ
- guide.m3u включает каналы с актуальной программой и доступным логотипом
- extended.m3u содержит также HTTP-потоки

EPG — https://epg.one/edem.xml.gz

GitHub Actions запускает проверку в 03:17 UTC ежедневно. Для локальной проверки нужны Python 3.10+, curl и ffprobe. Выполните python3 update.py, затем python3 validate.py. Результаты зависят от страны и сети. При ошибке проверки опубликованные списки остаются прежними. Изменения хранятся в changes.log, резервные копии в .bak и истории Git.

Данные каналов и логотипы — [IPTV-org](https://github.com/iptv-org/database) (ODbL), [IPTV-org API](https://github.com/iptv-org/api), [EPG.one](https://epg.one/). Видео остаётся на серверах вещателей. Доступность потоков и совпадение программы с эфиром не гарантируются.
