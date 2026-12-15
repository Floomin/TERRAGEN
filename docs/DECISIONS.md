Этап S1.1: модель проекта и модель ограничений (FR-1..FR-4, FR-25, FR-27, FR-31, FR-32).

## Текущее состояние репозитория
- Python 3.14 only (requires-python = ">=3.14"), менеджер окружения uv, lock-файл без разветвления.
- Зависимости: numpy, scipy, numba, shapely, geopandas, pyogrio, rasterio, pyproj, fastapi, uvicorn, pydantic>=2. Dev: pytest, httpx, ruff, mypy (strict, плагин pydantic).
- GDAL встроен в wheels: rasterio (GDAL 3.12.2), pyogrio (GDAL 3.12.4), драйвер OpenFileGDB есть.
- Правило: растры пишем только через rasterio, векторы только через pyogrio; не смешивать в одном вызове.
- Ruff: line-length 100, правила E,F,W,I,UP,B,SIM,NPY,PERF,RUF. Все проверки (ruff, mypy src, pytest) сейчас зелёные, 7 тестов.
- Есть: src/terragen/seeds.py (tile_seed на BLAKE2b, FR-31), src/terragen/api/app.py (create_app, /health), пустые пакеты core/{constraints,terrain,hydrology,climate_geology,vegetation,resources,settlements,roads,graph,tiles,io,llm}, tests/test_seeds.py, tests/test_api.py.
- Известное предупреждение: Starlette объявил httpx в TestClient устаревшим (предлагает httpx2). Пока игнорируем.

## Решения, уже принятые
- Параметры, граф и лог храним в project.gpkg как JSON-колонки в таблицах без геометрии (по спеке).
- Структура папки проекта: project.gpkg, rasters/, cache/, exports/.
- Ядро считает в метрической CRS; пользователь выбирает CRS проекта (метрическая или WGS84 для отображения/экспорта).

## Задача этапа
1. core/constraints/models.py: Pydantic-модели Peak, River, Lake, Zone (+ базовый Constraint) с флагом hard|soft, стабильными id, признаком pinned/manual, расширяемыми атрибутами (FR-32). Геометрия как WKB/GeoJSON-совместимая через Shapely.
2. Иерархия параметров global -> zone -> object с правилом «локальное переопределяет общее» (FR-25) и функцией разрешения эффективных параметров.
3. core/io/project.py: создать/открыть/сохранить проект, схема метаданных (project seed, CRS, версия формата), запись и чтение ограничений в project.gpkg.
4. FR-4 (undo/redo): предложи дизайн журнала изменений (event log в project.gpkg); реализацию согласуем после выбора варианта.
5. Тесты: round-trip «сохранить -> открыть», валидация ограничений (hard-пик без высоты, пустая геометрия и т.п.), разрешение параметров, миграция версии формата.

## Что нужно уточнить или проверить в начале
- Как лучше хранить не-пространственные таблицы в GeoPackage (обычный sqlite3 + регистрация в gpkg_contents как attributes, или через pyogrio). Проверь по документации GeoPackage/GDAL, не по памяти.
- Где хранить hard-допуск высоты пика (open question в спеке): предложи место в модели и значение по умолчанию.
- Предложи 2-3 варианта дизайна undo/redo с рекомендацией.

Формат ответа: сначала подход и компромиссы, затем код небольшими проверяемыми шагами с тестами. Язык ответа русский, код и комментарии английские.