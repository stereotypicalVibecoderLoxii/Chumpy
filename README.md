<img src="assets/icon.svg" width="84" alt="Chumpy" />

# Chumpy for Linux & Wayland

Порт [ChumpyXRAY/Chumpy](https://github.com/ChumpyXRAY/Chumpy) на Linux (Qt 6 / QML + Xray-core), адаптированный под **Wayland**, **Hyprland** и тайлинговые оконные менеджеры.

> [!WARNING]
> **Внимание / Отказ от ответственности (AS IS):**
> - Этот порт создан в режиме **вайбкодинга с помощью нейросетей (LLM)** — в коде и работе программы **возможны баги**, неожиданные падения и шероховатости.
> - Проект распространяется по лицензии **[MIT](LICENSE)** строго **«КАК ЕСТЬ» (AS IS), без каких-либо гарантий**: автор не несёт никакой ответственности за работоспособность, сетевые настройки, сохранность данных или любые последствия запуска. Вы используете код и чините/настраиваете его под себя полностью на свой страх и риск.

## Возможности
- **Режимы работы (панель выбора как в Happ):**
  - **TUN** — системный VPN через нативный `tun` inbound Xray-core (`chumpyd` / Polkit) с обходом локальной сети (`Bypass LAN`) и DNS через `resolvectl`;
  - **Proxy** — локальный SOCKS5 + HTTP прокси без прав root (опционально выставляет системный прокси GNOME/KDE и `~/.config/chumpy/proxy.env`);
  - **Смешанный (Mixed)** — системный TUN + открытые локальные SOCKS5/HTTP порты одновременно.
- **Протоколы и подписки:** `VLESS` (Reality, Vision, XHTTP/SplitHTTP), `VMess`, `Trojan`, `Shadowsocks`, `Hysteria2` (`salamander`, `udphop`, `brutal`), `WireGuard`, `SOCKS`, `HTTP`, балансировщики (`random`, `roundrobin`, `leastping`, `leastload`), Clash YAML, Xray JSON, Sing-box JSON, заголовки `profile-title`, `subscription-userinfo`, `profile-logo`, `announce`, `routing`, спуфер Happ/INCY.
- **UI в стиле Material 3 Expressive:**
  - Адаптивная **двухпанельная раскладка** на широких тайлах (`>= 720px`) и одноколоночный/компактный режим для узких сплитов;
  - Анимация подключения `WavyConnectBar`, морфинг выбранного сервера в вращающийся 9-гранный `CookieBackdrop`, плавающая панель `FloatingBottomBar` с размытием стекла, живые графики трафика и потерь за 15 минут, статистика за неделю, обои с извлечением палитры и ч/б режимом оффлайн, RU/EN.
- **Интеграция с Wayland / Hyprland / Quickshell:**
  - Нативный Wayland (`app_id = dev.chumpy.Client`), системный трей `StatusNotifierItem` с закреплёнными серверами, буфер обмена (`wl-copy`/`wl-paste`), импорт QR-кодов из файла или с экрана (`grim` + `zbarimg`), обработчик ссылок `chumpy://add/...`.
  - Утилита [`chumpyctl`](chumpyctl) с JSON-выводом для биндов Hyprland и виджетов Quickshell/Waybar.

## Быстрый старт

[`install.sh`](install.sh) проверяет, чего не хватает, и доставляет **только отсутствующие обязательные зависимости** (`pacman`, `apt`, `dnf`, `zypper` + при необходимости локальный `.venv --system-site-packages` для Python-модулей из [`pyproject.toml`](pyproject.toml), `qt6-wayland` под Wayland и `Xray-core` в `bin/xray`). Уже установленное не трогается и не переустанавливается.

```bash
./install.sh          # проверит зависимости, добавит chumpy и chumpyctl в ~/.local/bin + .desktop
chumpy                # запуск GUI
```

*(Если зависимости уже стоят и нужно просто обновить ярлыки: `./install.sh --skip-deps`.)*

## Лицензия

- **Формально:** [`MIT License`](LICENSE) (как и оригинальный [ChumpyXRAY/Chumpy](https://github.com/ChumpyXRAY/Chumpy), со стандартным жёстким отказом от любых гарантий и ответственности).
- **По духу / по приколу — WTFPL v2:**
  > *DO WHAT THE FUCK YOU WANT TO PUBLIC LICENSE — Everyone is permitted to copy and distribute verbatim or modified copies of this license document, and changing it is allowed as long as the name is changed. 0. You just DO WHAT THE FUCK YOU WANT TO.* (Но помни, что автор ни за что не отвечает — всё на твой страх и риск!)

### Горячие клавиши в приложении (Tiling WM)
- `Ctrl+1..4` / `Alt+1..4` — Главная / Серверы / Статистика / Настройки
- `Ctrl+Return` — Подключить / Отключить
- `Ctrl+M` — Переключить режим (`TUN` → `Proxy` → `Смешанный`)
- `J` / `K` или `↑` / `↓` — Навигация по списку серверов
- `Ctrl+R` — Пинг серверов · `F5` — Обновить подписку · `Esc` — Закрыть меню/окно

### Hyprland и Quickshell
- Готовые правила и бинды для Hyprland: [`integrations/hyprland-chumpy.conf`](integrations/hyprland-chumpy.conf)
- Виджет для Quickshell: [`integrations/quickshell/ChumpyWidget.qml`](integrations/quickshell/ChumpyWidget.qml)
- Чтобы TUN/Смешанный режим включался без окна пароля Polkit, можно установить systemd-сервис [`integrations/chumpyd.service`](integrations/chumpyd.service) (инструкция выводится в `./install.sh`).
