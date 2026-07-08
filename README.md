# Health Risk Analysis System

靽憌?憸券??蝟餌絞?臭???璅⊥?頛詨??撠???頂蝯勗?交蝝?摮????唾?蝬脤????嚗??勗??芰? tool 頧?????批捆嚗?鈭斤策?梁????芋蝯??瑽?鞈???
??畾萇????舀?銝?靘??蝙?刻撓?交??銝虜?臭蝙?函?鞈?嚗敺?鞈?摨急閰Ｕ霅?霅AG?靽∪漲?? Agent ??蝯◢?芸??摰蝷?
## Current Status

撌脣???

- Text Tool嚗蝙?刻???頛詨??摮??xt/json 頛詨
- Image Tool嚗??撓?乓penAI Vision ???asyOCR ??xt/json 頛詨
- Speech Tool嚗閮?頛詨?penAI speech-to-text?xt/json 頛詨
- Link Tool嚗RL 頛詨?迤??RL 皜??etry/timeout?SON-LD/trafilatura/boilerplate trimming?mbedded_images ???皜?xt/json 頛詨
- Semantic Extraction Module嚗??entities?laims?vidence_mentions?abel_information
- Research Pipeline v1嚗??text/image/speech/link ?車頛詨??semantic_extraction

撠摰? / ?芯??挾嚗?
- Link embedded_images -> Image Tool ?游?
- 鞈?摨急閰?- ?亥???
- RAG
- ?臭縑摨血???Agent
- ?勗???Agent
- LINE 銝脫

## Project Structure

```text
health_risk_analysis_system/
|
??? image_tool/
??? link_tool/
??? speech_tool/
??? text_tool/
??? semantic_extraction/
??? research_pipeline/
??? docs/
??? .env.example
??? .gitignore
??? README.md
??? requirements.txt
```

- `text_tool/`嚗??蝙?刻?亥撓?亦?蝝?摮?- `image_tool/`嚗?????雿輻 OpenAI Vision ??EasyOCR ??????????- `speech_tool/`嚗??閮?雿輻 OpenAI speech-to-text 頧?????- `link_tool/`嚗??雯??URL嚗?迤?? embedded image ?皜??- `semantic_extraction/`嚗?蝔株撓?亙?函?銝虜隤??賢?璅∠???- `research_pipeline/`嚗ntegration Pipeline v1嚗葡?亙?蝔?tool ??semantic_extraction??- `knowledge_retrieval/`新增模組，可離線查詢成分/食物/藥物衝突 - `docs/`嚗???獢?瑽??瘜冽?鈭???
## System Flow

```mermaid
flowchart LR
    A[Text Input] --> T[Text Tool]
    B[Image Input] --> I[Image Tool]
    C[Speech Input] --> S[Speech Tool]
    D[Link Input] --> L[Link Tool]

    T --> E[Semantic Extraction]
    I --> E
    S --> E
    L --> E

    E --> F[Structured Semantic Result]
```

## Environment Setup

撱箄降雿輻 Python 3.12???寧?遣蝡蒂???啣?嚗?
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

macOS/Linux ?臭蝙?剁?

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```
隢?閬??祕 `.env` ??API Key 銝??GitHub??
## ?啣?霈閮剖?

?砍?獢蜓閬蝙?冽?桅???`.env` 蝞∠? API Key ?憓??詻???鋆?`.env.example` ??`.env`嚗?
```bash
cp .env.example .env
```

Windows ?臭蝙?剁?

```cmd
copy .env.example .env
```

?亥??冽?桅? `.env` 憛怠?芸楛??OpenAI API Key ??LINE Channel 鞈?嚗?
```text
OPENAI_API_KEY=your_openai_api_key_here
LINE_CHANNEL_ACCESS_TOKEN=your_line_channel_access_token_here
LINE_CHANNEL_SECRET=your_line_channel_secret_here

SUPABASE_URL=
SUPABASE_KEY=
```

`OPENAI_API_KEY` ?冽 OpenAI Vision?peech-to-text ??semantic extraction?LINE_CHANNEL_ACCESS_TOKEN` ??`LINE_CHANNEL_SECRET` ?冽 `line_demo_app`?SUPABASE_*` ?舀靘??澈?挾雿輻嚗??demo ?舐?蝛箝?
隢?閬??祕 `.env` 銝 GitHub??摮?clone 撠?敺??閬銵遣蝡撌梁? `.env`??摮??冗隞 fallback 霈?撌梁? `.env`嚗?撱箄降銋???蝘駁??鞈?憭曆葉??撖?`.env`嚗?????`.env.example`嚗?撖?key 蝯曹??曉?寧??`.env`??
?臭誑?其誑銝?隞斗炎?亦??獢?鈭?`.env` 瑼???`.gitignore` ???

```bash
python scripts/check_env_files.py
```

## Run Pipeline Examples

隞乩??誘?賢??寧?銵?銝阡? `research_pipeline/main.py` 頝??蝔?
Text pipeline嚗?
```powershell
python research_pipeline/main.py --type text --text "?狡靽憌?摰?迂?臭誑?孵??∠?銝行????怠???
```

Image pipeline嚗?
```powershell
python research_pipeline/main.py --type image --image-path image_tool/inputs/test.jpg
```

Speech pipeline嚗?
```powershell
python research_pipeline/main.py --type speech --audio-path speech_tool/inputs/test_claim.m4a
```

Link pipeline嚗?
```powershell
python research_pipeline/main.py --type link --url "https://example.com/article"
```

Link pipeline v2 also supports embedded image analysis:

```powershell
python research_pipeline/main.py --type link --url "https://example.com/article" --include-link-images
```

憒??芣瑼Ｘ瘚???撖怠 pipeline output嚗?? `--no-save`??
## Outputs

?芋蝯?撠?箏神?亥撌梁? `outputs/` ?桅?嚗?憒?

- `text_tool/outputs/`
- `image_tool/outputs/`
- `speech_tool/outputs/`
- `link_tool/outputs/`
- `semantic_extraction/outputs/`
- `research_pipeline/outputs/`

?寧??`.gitignore` ?蕭??generated output 瑼?嚗?靽? `outputs/.gitkeep`嚗靘?GitHub 銝雁?征鞈?憭曄?瑽?
## Notes for Teammates

- ?寧??`requirements.txt` ?舀??pipeline ?函?蝯曹?靘陷皜??- ??撠????`requirements.txt` 隞????臭??桃?瑁?璅∠??蝙?具?- 隢?? `research_pipeline/` ?瑁??游?皜祈岫嚗閬??澆銝璅∠?嚗??脣閰脫芋蝯霈?芸楛??README??- 銝??漱 `.env`???祉憓ache ??outputs ?Ｙ??
## Knowledge Retrieval v0.1

`knowledge_retrieval/` provides an offline Local CSV Adapter for possible ingredient, food, supplement, and drug interaction lookup.

- Research Pipeline keeps Knowledge Retrieval disabled by default. Enable it with `--include-knowledge-retrieval`.
- LINE demo enables Knowledge Retrieval by default through `ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT`.
- Pipeline JSON includes `knowledge_retrieval_stage` with `enabled`, `status`, `result`, and `error`.
- `not_found` means no match was found in the local dataset. It must not be treated as proof of safety.
- Results are reference-only and are not medical advice.

Example:

```powershell
python research_pipeline/main.py --type text --text "product alpha with drug beta" --include-knowledge-retrieval
```

## Knowledge Retrieval Adapters

Knowledge Retrieval now supports two adapters:

- `local_csv`: stable default, backed by `health_triples_with_reasons.csv`.
- `neo4j`: optional next-stage knowledge graph lookup.

Local CSV remains the fallback source. If Neo4j is missing, has no password, cannot connect, or fails during query, the system can continue with Local CSV and records fallback metadata in `knowledge_retrieval_stage.result.fallback`.

Neo4j setup uses root `.env` values:

```text
NEO4J_URI=bolt://localhost:7687
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=your_neo4j_password_here
NEO4J_DATABASE=neo4j
```

Import CSV data into Neo4j:

```powershell
cd knowledge_retrieval
python main.py --import-to-neo4j
```

Use Neo4j in Research Pipeline:

```powershell
python research_pipeline/main.py --type text --text "我每天吃魚油，也有服用抗凝血劑。" --include-knowledge-retrieval --knowledge-adapter neo4j
```
