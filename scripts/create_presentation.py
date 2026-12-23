from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR

prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)

# Slide 1: Title
slide = prs.slides.add_slide(prs.slide_layouts[0])
title = slide.shapes.title
subtitle = slide.placeholders[1]
title.text = "Цифров двойник на детските площадки в София"
subtitle.text = "Университетски проект \u2022 Етап 6 \u2022 2026-2027\nЕкип: Нели Илиева, Йоанна Стоева, Мартин Христов, Надежда Донева"

# Slide 2: Project Overview
slide = prs.slides.add_slide(prs.slide_layouts[1])
slide.shapes.title.text = "Общ преглед на проекта"
content = slide.placeholders[1]
tf = content.text_frame
tf.text = "Аналитичен (data-driven) дигитален двойник на 1839 детски площадки в Столична община"
p = tf.add_paragraph()
p.text = "Четири ключови въпроса:"
p.level = 1
for q in ["Къде са площадките и какви са техните характеристики?", "Колко жители и деца 0\u201314 г. достигат пеша за 5/10/15 мин?", "Кои райони са недостатъчно обслужени?", "Какво се променя при даден сценарий и къде нова площадка би дала най-голяма полза?"]:
    p = tf.add_paragraph()
    p.text = q
    p.level = 2

# Slide 3: Architecture
slide = prs.slides.add_slide(prs.slide_layouts[1])
slide.shapes.title.text = "Архитектура"
content = slide.placeholders[1]
tf = content.text_frame
tf.text = "Две фази:"
p = tf.add_paragraph()
p.text = "Офлайн (ETL, Python + GeoPandas + rasterio): одит, нормал., население \u2192 клетки, изохрони (Valhalla), access, KPI, кандидати"
p.level = 1
p = tf.add_paragraph()
p.text = "Онлайн (ASP.NET Core API + React): четене на предизчислени резултати, Valhalla само при добавяне на площадка"
p.level = 1
for item in ["PostgreSQL + PostGIS (single source of truth)", "Valhalla за пешеходни изохрони (4.5 km/h)", "OGC API \u2013 Features (Core + GeoJSON)", "React + MapLibre GL JS frontend"]:
    p = tf.add_paragraph()
    p.text = item
    p.level = 1

# Slide 4: Data Sources
slide = prs.slides.add_slide(prs.slide_layouts[1])
slide.shapes.title.text = "Източници на данни"
content = slide.placeholders[1]
tf = content.text_frame
tf.text = "3+ източника:"
for item in ["Sofia Urban Data (1839 площадки, 18.04.2019, CC BY 4.0)", "OpenStreetMap (пешеходна мрежа, ODbL)", "WorldPop 2023 (население по 100 m клетки, оценка)", "НСИ (валидация на районно население)"]:
    p = tf.add_paragraph()
    p.text = item
    p.level = 1

# Slide 5: Baseline Results
slide = prs.slides.add_slide(prs.slide_layouts[1])
slide.shapes.title.text = "Базови резултати (KPI)"
content = slide.placeholders[1]
tf = content.text_frame
tf.text = "Достъпност в града (WorldPop 2023):"
for item in ["5 мин: 58.0% жители / 58.0% деца", "10 мин: 78.3% жители / 78.3% деца", "15 мин: 87.6% жители / 87.6% деца", "Средно време до най-близка площадка: 7.2 мин", "Без 15-мин достъп: 167 094 жители (12.4%)", "Разлики по райони: Витоша +127%, Красно село -35% vs НСИ"]:
    p = tf.add_paragraph()
    p.text = item
    p.level = 1

# Slide 6: Scenarios & Recommendations
slide = prs.slides.add_slide(prs.slide_layouts[1])
slide.shapes.title.text = "Сценарии и препоръки"
content = slide.placeholders[1]
tf = content.text_frame
tf.text = "What-if симулация:"
for item in ["Add / Remove / Close на площадка", "Baseline | Scenario сравнение (град + райони)", "Препоръки: greedy избор (\u0394Pop 0.5 / \u0394Time 0.2 / Equity 0.3)", "Обяснение с реални числа + предупреждение \"не е проверено на терен\"", "Интерактивен UI: карта, панели, слойове, история на промени"]:
    p = tf.add_paragraph()
    p.text = item
    p.level = 1

# Slide 7: Tech Stack & Verification
slide = prs.slides.add_slide(prs.slide_layouts[1])
slide.shapes.title.text = "Технологии и верификация"
content = slide.placeholders[1]
tf = content.text_frame
tf.text = "Стек:"
for item in ["React + TypeScript + Vite + MapLibre GL JS", "ASP.NET Core 10 + Npgsql + Dapper", "PostgreSQL 17 + PostGIS 3.5", "Valhalla 3.5.1 (Docker)", "Python ETL (GeoPandas, rasterio, pytest)", "Docker Compose (db, valhalla, api, etl)"]:
    p = tf.add_paragraph()
    p.text = item
    p.level = 1
tf.add_paragraph().text = "Тестове:"
for item in ["ETL: 14 теста (6 unit + 8 data-quality)", "API: 13 xUnit интеграционни теста", "Performance: всички цели изпълнени (UI 3s, KPI 67ms, scenario ~2.8s)", "Clean-copy start: PASS (чист клон на HEAD)"]:
    p = tf.add_paragraph()
    p.text = item
    p.level = 1

# Slide 7b: Demo Script
slide = prs.slides.add_slide(prs.slide_layouts[1])
slide.shapes.title.text = "Демо сценарий"
content = slide.placeholders[1]
tf = content.text_frame
tf.text = "1. Общ преглед на картата + районно покритие (5/10/15 мин)"
p = tf.add_paragraph()
p.text = "2. Клик върху площадка \u2192 панелен профил (атрибути, достъп, критичност)"
p.level = 1
p = tf.add_paragraph()
p.text = "3. \"Затвори временно\" на висока критичност \u2192 загубено население"
p.level = 1
p = tf.add_paragraph()
p.text = "4. \"Добави площадка\" в недообслужен район \u2192 KPI придобивки"
p.level = 1
p = tf.add_paragraph()
p.text = "5. \"Предложи площадки\" \u2192 рангиран списък с обяснения \u2192 \"Приложи в сценария\""
p.level = 1
p = tf.add_paragraph()
p.text = "6. Baseline | Scenario табла + превключване на слойове (Слоеве бутон)"
p.level = 1
p = tf.add_paragraph()
p.text = "7. OGC API \u2013 Features: заредете /ogc/collections/playgrounds/items в QGIS"
p.level = 1

# Slide 8: Limits & Assumptions
slide = prs.slides.add_slide(prs.slide_layouts[1])
slide.shapes.title.text = "Ограничения и предположения"
content = slide.placeholders[1]
tf = content.text_frame
tf.text = "Аналитичен, не реално-времеви двойник"
p = tf.add_paragraph()
p.text = "Население = статистическа оценка (WorldPop), не преброяване"
p.level = 1
p = tf.add_paragraph()
p.text = "Достъпност = пеша от най-близка точка на мрежата (без влизания, огради, сигурност)"
p.level = 1
p = tf.add_paragraph()
p.text = "Кандидат-локации = аналитични, изискват теренна проверка"
p.level = 1
p = tf.add_paragraph()
p.text = "Данни за площадки = снимка от 18.04.2019"
p.level = 1

# Slide 9: Deliverables & Repo
slide = prs.slides.add_slide(prs.slide_layouts[1])
slide.shapes.title.text = "Резултати и репозиторий"
content = slide.placeholders[1]
tf = content.text_frame
tf.text = "D4.1 Код: GitHub repo (docker compose up \u2192 http://localhost:8080)"
p = tf.add_paragraph()
p.text = "D4.2 Документация: README, openapi.yaml, audit/baseline/performance/test_protocol"
p.level = 1
p = tf.add_paragraph()
p.text = "D4.3 Презентация: този файл"
p.level = 1
p = tf.add_paragraph()
p.text = "Tag: v1.0.0 (freeze)"
p.level = 1

# Save
prs.save("docs/demo_presentation.pptx")
print("Presentation saved to docs/demo_presentation.pptx")