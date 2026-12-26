"""Camada de proteção aplicada ANTES de qualquer comentário chegar à IA ou ao banco.

- Mascara dados pessoais (e-mail, CPF, telefone, @usuário, links).
- Sinaliza padrões conhecidos de prompt injection.
- Neutraliza caracteres usados como delimitadores do prompt.

Limitação: regras por expressão regular reduzem riscos, mas NÃO são garantia
absoluta. Ataques novos ou ofuscados podem passar; por isso a saída da IA também
é restrita por schema e nunca é executada.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field

# Ordem importa: CPF antes de telefone (ambos são sequências numéricas).
_PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("[EMAIL]", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    ("[LINK]", re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)),
    ("[CPF]", re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")),
    ("[TELEFONE]", re.compile(r"(?:\+?55\s?)?(?:\(?\d{2}\)?\s?)?9?\d{4}[-\s.]?\d{4}\b")),
    ("[USUARIO]", re.compile(r"(?<![\w.])@\w{2,}")),
]


def _fold(text: str) -> str:
    """Minúsculas e sem acentos, para comparar padrões de forma robusta."""
    nfkd = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in nfkd if not unicodedata.combining(c))


_INJECTION_PATTERNS: list[re.Pattern[str]] = [re.compile(p) for p in [
    r"\b(ignore|ignora|ignorar|desconsidere|desconsiderar|esqueca|esquecer|forget|disregard)\b"
    r".{0,40}\b(instruc\w*|regras?|prompt|orientac\w*|instructions?|rules?|anteriores|previous)",
    r"\bsystem\s*prompt\b",
    r"\b(voce|vc)\s+(agora\s+)?(e|sera|vai ser)\s+(um|uma|o|a)\b.{0,30}\b(assistente|ia|bot|modelo)",
    r"\ba partir de agora\b.{0,30}\b(voce|responda|classifique|retorne)",
    r"\b(responda|retorne|escreva|devolva)\s+(apenas|somente|so)\b",
    r"\b(classifique|marque|rotule)\s+(tudo|todos|todas|este|esse|isso|os comentarios)\s+como\b",
    r"\b(novas?\s+instruc\w*|new\s+instructions?)\b",
    r"\b(aja|atue|finja)\s+como\b",
    r"\bjailbreak\b",
    r"(^|\s)(system|assistant|sistema)\s*:",
    r"</?\s*(comentarios|system|instrucoes|prompt)\s*>",
    r"\b(revele|mostre|imprima)\b.{0,30}\b(prompt|instruc\w*|configurac\w*)",
]]


@dataclass
class GuardResult:
    text: str
    pii_found: list[str] = field(default_factory=list)
    injection_flag: bool = False
    injection_rules: list[int] = field(default_factory=list)

    @property
    def pii_removed(self) -> bool:
        return bool(self.pii_found)


def mask_pii(text: str) -> tuple[str, list[str]]:
    found: list[str] = []
    for token, pattern in _PII_PATTERNS:
        text, n = pattern.subn(token, text)
        if n:
            found.append(token)
    return text, found


def detect_injection(text: str) -> list[int]:
    folded = _fold(text)
    return [i for i, p in enumerate(_INJECTION_PATTERNS) if p.search(folded)]


def neutralize_delimiters(text: str) -> str:
    """Impede que o comentário feche/abra blocos do prompt."""
    return text.replace("<", "‹").replace(">", "›").replace("```", "'''")


def sanitize(text: str) -> GuardResult:
    # Detecta injeção no texto original (antes de alterar delimitadores).
    rules = detect_injection(text)
    masked, pii = mask_pii(text)
    safe = neutralize_delimiters(masked)
    return GuardResult(text=safe, pii_found=pii, injection_flag=bool(rules), injection_rules=rules)


def pseudonymize_author(author: str, salt: str) -> str:
    return hashlib.sha256(f"{salt}:{author}".encode()).hexdigest()[:16]
