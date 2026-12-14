<img src="assets/icon.svg" width="84" alt="Chumpy" />

# Chumpy for Linux & Wayland

Расширенный десктопный порт клиента [ChumpyXRAY/Chumpy](https://github.com/ChumpyXRAY/Chumpy) для Linux (Qt 6 / QML + Xray-core), оптимизированный под **Wayland**, **Hyprland** и тайлинговые оконные менеджеры. Проект отличается от оригинальной мобильной версии рядом системных доработок под настольный Linux.

> [!NOTE]
> **Отказ от ответственности (AS IS):**
> Данный порт является экспериментальной разработкой, выполненной с использованием ИИ-инструментов, и может содержать ошибки. Программное обеспечение предоставляется **«КАК ЕСТЬ» (AS IS)**, без каких-либо прямых или подразумеваемых гарантий; автор не несёт ответственности за стабильность работы, сетевую конфигурацию или любые последствия использования.

## Основные возможности и доработки
- **Режимы работы:** `TUN` (через `chumpyd` / Polkit, `resolvectl` и обход локальной сети), `Proxy` (локальные SOCKS5/HTTP без прав root) и `Смешанный (Mixed)`.
- **Протоколы и подписки:** `VLESS` (Reality, Vision, XHTTP/SplitHTTP), `VMess`, `Trojan`, `Shadowsocks`, `Hysteria2`, `WireGuard`, `SOCKS`, `HTTP`, балансировщики (`random`, `roundrobin`, `leastping`, `leastload`), Clash YAML, Xray/Sing-box JSON, кастомные `geosite`/`geoip` правила.
- **Встроенный Zapret (`nfqws` + `0x40000000`):** Chumpy сам запускает собственный встроенный `bin/nfqws` (изолированная очередь `221` в `nftables`/`iptables`) для `Direct`-трафика и маркирует VPN/TUN-трафик меткой `0x40000000`, не завися от сторонних сервисов Zapret. Пресеты стратегий: `general_alt9`, `general`, `general_alt`, `general_alt4`, `multidisorder`, `simple_fake`.
- **Раздельный прокси и Zapret по программам:** выбор установленных (`.desktop`) и запущенных приложений с раздельным переключением `Без VPN` и включением `Zapret` для каждой выбранной программы.
- **Интерфейс и мониторинг:** адаптивная двухпанельная/компактная раскладка Material 3 Expressive, 5-минутные графики скорости и потерь пакетов с отмоткой назад, недельная статистика, пакетный пинг, автозапуск с системой (`~/.config/autostart`).
- **Интеграция с Wayland / Hyprland / Quickshell:** системный трей (`StatusNotifierItem`), `wl-copy`/`wl-paste`, импорт QR (`grim` + `zbarimg`), `chumpy://add/...`, CLI [`chumpyctl`](chumpyctl) с JSON-выводом.

## Быстрый старт

Скачайте готовый архив из раздела **[Releases](https://github.com/stereotypicalVibecoderLoxii/Chumpy/releases)** (или клонируйте ветку `linux`), распакуйте и запустите установочный скрипт:

```bash
./install.sh
chumpy
```

[`install.sh`](install.sh) проверяет наличие компонентов (`pacman`, `apt`, `dnf`, `zypper`), устанавливает только недостающие обязательные зависимости (при необходимости через `.venv --system-site-packages`, скачивание `Xray-core` в `bin/xray` и `nfqws` из `bol-van/zapret` в `bin/nfqws`) и регистрирует команды `chumpy` и `chumpyctl` в `~/.local/bin`. Уже установленное не перезаписывается. Для обновления одних ярлыков без проверки пакетов используйте `./install.sh --skip-deps`.

### Горячие клавиши и интеграции
- `Ctrl+1..4` / `Alt+1..4` — переключение вкладок · `Ctrl+Return` — подключить/отключить · `Ctrl+M` — сменить режим
- `J` / `K` или `↑` / `↓` — выбор сервера · `Ctrl+R` — пинг · `F5` — обновить подписку · `Esc` — закрыть окно/диалог
- Конфигурация Hyprland: [`integrations/hyprland-chumpy.conf`](integrations/hyprland-chumpy.conf)
- Виджет Quickshell: [`integrations/quickshell/ChumpyWidget.qml`](integrations/quickshell/ChumpyWidget.qml)
- Systemd-демон для `TUN` без запроса пароля Polkit: [`integrations/chumpyd.service`](integrations/chumpyd.service)

## Лицензия
Проект распространяется под двойной лицензией — на выбор пользователя:
- **[MIT License](LICENSE)** — стандартная свободная лицензия (совместимая с оригинальным проектом) с полным отказом от гарантий и ответственности автора.
- **WTFPL v2 (Do What The Fuck You Want To Public License):**
  > *0. You just DO WHAT THE FUCK YOU WANT TO.*

## Использованные проекты
- [ChumpyXRAY/Chumpy](https://github.com/ChumpyXRAY/Chumpy) — оригинальный клиент и интерфейс Material 3 Expressive (`MIT`).
- [XTLS/Xray-core](https://github.com/XTLS/Xray-core) — прокси и TUN-ядро.
- [Sergeydigl3/zapret-discord-youtube-linux](https://github.com/Sergeydigl3/zapret-discord-youtube-linux) и [bol-van/zapret](https://github.com/bol-van/zapret) — схема меток и правил `nftables`/`iptables` (`0x40000000`) для режима совместимости с Zapret.
