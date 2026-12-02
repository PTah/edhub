# Отправка журнала (EDSM / EDDN / INARA)

EDHUD может **вживую** отправлять события журнала Elite Dangerous в сервисы
сообщества. Это опционально и включается в **Настройках**.

| Сервис | Настройка | Учётка | Что уходит |
|---|---|---|---|
| **EDSM** | Commander + API key | Личный ключ EDSM | Прыжки с координатами, сканы, стыковка, FSS/SAA и т.п. (`api-journal-v1`) |
| **EDDN** | Галочка «Отправлять в EDDN» | Не нужна | Живые `Scan`, `FSDJump`, `Location`, `Docked`, `SAASignalsFound`, `FSSBodySignals`, `CodexEntry`, `FSSDiscoveryScan` → `https://eddn.edcd.io:4430/upload/` |
| **INARA** | Commander + API key | Личный ключ INARA | Только перемещения: `FSDJump`, `Location`, `CarrierJump`, `Touchdown` → `https://inara.cz/inapi/v1/` |

У **Spansh** нет публичного API записи. Он (и часть данных тел в INARA) берёт
поток из **EDDN**.

English: [data-uploads.en.md](data-uploads.en.md).

## Требования

* В настройках разрешена сеть (`allow_network`).
* Только **Live** (Odyssey / Horizons 4.x). Legacy 3.8 не отправляется.
* Не заливайте старые журналы в EDDN/INARA (сервисы ждут live-данные). EDSM
  может один раз дослать позиционные события (`FSDJump` / `Location` /
  `CarrierJump` с `StarPos`) при включении.

## EDDN

* Без API-ключа. В заголовке: `uploaderID` = имя командира, `softwareName` = `EDHUD`.
* Успехи пишутся в `%LOCALAPPDATA%\EliteDangerousHUD\eddn-sent.json`.
* Приём живого фида (`eddn_enabled`) и отправка (`eddn_upload`) — разные флаги.

## EDSM

* Нужны имя командира и API key из EDSM.
* Прогресс: `edsm-sent.json`.

## INARA

* Нужны имя командира и персональный API key из [настроек INARA](https://inara.cz/).
* В запросе `appName`: **`EDHUD`**. Имя должно быть **в whitelist** у INARA
  (см. [developer guide](https://inara.cz/elite/inara-api-devguide/)). Иначе ответ:
  `This application has no access allowed`.
* Сканы тел **не** уходят через INARA API; включите отправку в EDDN, чтобы INARA
  могла забрать их из шины.
* Прогресс: `inara-sent.json`.

## Приватность

Уходят только события из вашего журнала. API-ключи лежат в локальном
`config.json` и в репозиторий не коммитятся.
