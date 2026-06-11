OPENAI_TRANSCRIPTION_MODEL = "gpt-4o-transcribe"

DEFAULT_OUTPUT_DIR = "outputs"

MAX_AUDIO_FILE_SIZE_MB = 25

SUPPORTED_AUDIO_EXTENSIONS = [
    ".mp3",
    ".mp4",
    ".mpeg",
    ".mpga",
    ".m4a",
    ".wav",
    ".webm",
    ".ogg",
    ".flac",
]

TRANSCRIPTION_PROMPT = """
請將這段音訊精確轉寫為繁體中文或原語言文字，不要摘要、不要改寫。
若音訊中出現保健食品、營養補充品、醫療宣稱、產品名稱或奇怪的新詞，請盡量保留原始說法。
請保留合理標點，讓逐字稿可閱讀。
"""
