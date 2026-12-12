import ssl
import sys

from groq import DefaultHttpxClient, Groq


def create_groq_client(api_key: str) -> Groq:
    if sys.platform == "win32":
        return Groq(
            api_key=api_key,
            http_client=DefaultHttpxClient(verify=ssl.create_default_context()),
        )
    return Groq(api_key=api_key)
