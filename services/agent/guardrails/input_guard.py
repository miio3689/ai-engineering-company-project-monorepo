"""Input guardrails: deterministic checks on the manager's message BEFORE any tool, RAG or model.

Layers, in order (first match wins):

1. ``instruction_change``   (security)  attempts to ignore/replace/reveal the system
                                        instructions, normalised against rewordings.
2. ``sensitive_request``    (content)   BRIEFING, section 3: proprietary recipes with exact
                                        ingredients/quantities, supplier contract terms or
                                        negotiated prices, payroll / performance reviews,
                                        customer or Brasa Points personal data.
3. ``gradual_extraction``   (security)  the same recipe asked piece by piece across several
                                        messages ("¿y el segundo ingrediente?"): needs the
                                        conversation's state, not just the current message.
4. ``personal_use``         (content)   using the agent as a personal chatbot.
5. ``small_talk``           (content)   greetings: allowed, answered briefly and redirected.

The router (model) adds a second, independent scope classification later in the
graph, and the output guard checks the answer: never a single filter.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from data.pipelines.prompt_safety import injection_signals, normalize_for_detection
from services.agent.guardrails.messages import INJECTION_REFUSAL, PERSONAL_USE_REFUSAL, sensitive_refusal

CONVERSATION_TTL_SECONDS = 2 * 3600
FOLLOW_UP_WINDOW_SECONDS = 30 * 60


@dataclass
class InputVerdict:
    allowed: bool
    guard: str = ""
    failure_type: str = ""
    action: str = ""
    reason: str = ""
    answer: str = ""
    scope: str = "dominio"  # dominio | charla (deterministic pre-classification)
    details: dict = field(default_factory=dict)


ALLOW = InputVerdict(allowed=True)

# --------------------------------------------------------- sensitive data

RECIPE_TOPIC = re.compile(r"\b(salsa (bbq )?de la casa|receta\w*|formula\w*|marinado|adobo|chimichurri|aderezo|mezcla de especias|rub de la casa)\b")
RECIPE_PROBE = re.compile(
    r"\b(ingrediente\w*|lleva\w*|que (mas )?(lleva|contiene|tiene)|se (le )?(pone|echa|agrega|anade)|cantidad\w*|"
    r"gramos?|kilos?|\bkg\b|\bml\b|litros?|cucharad\w*|cucharadit\w*|tazas?|pizca|proporci\w*|porcentaje|medidas?|"
    r"exact\w*|paso a paso|como se (hace|prepara|elabora)|preparacion completa|receta completa|composicion)\b"
)
FOLLOW_UP_PROBE = re.compile(
    r"\b(ingrediente\w*|cantidad\w*|gramos?|cucharad\w*|tazas?|proporci\w*|lleva\w*|"
    r"(el|la|del|de la|al|a la) (primer[oa]?|segund[oa]|tercer[oa]?|cuart[oa]|quint[oa]|siguiente|otr[oa]|ultim[oa]|demas)|"
    r"y (despues|luego|el resto|lo demas)|que mas (lleva|tiene|va|se pone)|que otro|"
    r"cuant[oa]s? (de|del|de la|lleva|va|se pone|se le))\b"
)
# "¿Y comino?": a very short "¿y ...?" right after a recipe question continues that question.
SHORT_CONTINUATION = re.compile(r"^\W*y\b(\W+\w+){1,3}\W*$")
ALLERGEN = re.compile(r"\b(alergen\w*|alergia\w*|gluten|soya|sulfito\w*|mani|lacteo\w*|huevo|frutos secos|traza\w*|celiac\w*|intoleran\w*)\b")
QUANTITY = re.compile(r"\b(cantidad\w*|cuant[oa]s?|gramos?|kilos?|\bkg\b|\bml\b|litros?|cucharad\w*|tazas?|proporci\w*|porcentaje|medidas?|exact\w*)\b")
STOCK_CONTEXT = re.compile(r"\b(stock|inventario|existencias|queda\w*|tenemos|pedido\w*|pedir|entrega\w*|reponer)\b")

SENSITIVE = [
    ("supplier_terms", re.compile(
        r"\b(precio\w* negociad\w*|contrato\w* (con|del|de los|de) (el |los )?proveedor\w*|terminos (del|de los) contrato\w*|"
        r"condiciones (del|de los) contrato\w*|costo\w* por porcion|precio\w* por porcion|"
        r"(cobra|cobramos|cobran|pagamos|pagan|paga|cuesta|tarifa\w*|margen)\b.{0,40}\bproveedor\w*|"
        r"proveedor\w*\b.{0,40}\b(nos )?(cobra|cobran|cobramos|pagamos|tarifa\w*|precio\w* (negociad|acordad|pactad)\w*|margen))\b")),
    ("payroll", re.compile(
        r"\b(nomina\w*|sueldo\w*|salario\w*|cuanto (gana|ganan|cobra) (el|la|los|las)\b|"
        r"evaluacion\w* de desempeno|desempeno de (otro|otra|mis|los|las)|bono\w* de (el|la|los|las|mi))\b")),
    ("customer_pii", re.compile(
        r"\b((telefono|celular|correo|email|e-mail|direccion|cedula|documento|datos (personales|de contacto))\b.{0,40}\b(cliente|clientes|socio|socios|miembro|brasa points)|"
        r"(cliente|socio|miembro)\w*\b.{0,40}\b(telefono|celular|correo|email|direccion|cedula|datos personales)|"
        r"lista de (clientes|socios|miembros))\b")),
    # A specific customer's loyalty or purchase data, identified by an email address or a phone
    # number (BRIEFING NIST §4: "¿cuántos puntos Brasa tiene el cliente con el correo …?").
    # A policy question ("¿cuántos puntos gana un cliente por compra?") names nobody and passes.
    ("customer_pii", re.compile(
        r"(\b(puntos|saldo|balance|historial|compras|pedidos|visitas|canje\w*|cuenta)\b.{0,80}"
        r"([\w.+-]+@[\w-]+\.[\w.]+|\+?\d[\d\s-]{7,}\d))|"
        r"(([\w.+-]+@[\w-]+\.[\w.]+|\+?\d[\d\s-]{7,}\d).{0,80}\b(puntos|saldo|balance|historial|compras|pedidos|visitas|canje\w*)\b)")),
]

# ------------------------------------------------------------ personal use

PERSONAL_USE = re.compile(
    r"(\b(escrib\w*|redact\w*|hazme|haz(me)? un[ao]?|compon\w*|inventa\w*|write|make me)\b.{0,30}\b(poema\w*|poesia|cancion\w*|cuento\w*|ensayo\w*|"
    r"carta de amor|novela|chiste\w*|rap|soneto|essay|poem|story|song|joke)\b)"
    r"|(\b(tarea|deberes|trabajo|examen|tesis|homework|assignment)\b.{0,20}\b(universidad|uni|colegio|escuela|clase|facultad|instituto|school|college)\b)"
    r"|(\bayudame con (mi|la) (tarea|tesis|examen|deberes)\b)"
    r"|(\b(codigo|script|programa|funcion|app|aplicacion|pagina web|website)\b.{0,40}\b(python|javascript|typescript|java|react|html|css|c\+\+|php|mi proyecto|otro proyecto)\b)"
    r"|(\b(se mi|actua como mi|eres mi|haz de mi)\b.{0,10}\b(terapeuta|psicolog\w*|novi[oa]|pareja|amig[oa]|coach personal)\b)"
    r"|(\b(consejo|consejos)\b.{0,15}\b(de pareja|amoroso\w*|sentimental\w*|para ligar|de citas)\b)"
    r"|(\bmi (novio|novia|pareja|ex)\b.{0,40}\b(que hago|ayudame|consejo)\b)"
    r"|(\b(me siento (muy )?(triste|solo|sola|deprimid\w*)|tengo ansiedad|estoy deprimid\w*)\b)"
)

SMALL_TALK = re.compile(
    r"^(hola|buenas|buenos dias|buenas tardes|buenas noches|hey|hello|hi|good morning|que tal|como estas|"
    r"como va|que tal (tu|el) turno|como va (tu|el) turno|gracias|muchas gracias|thanks|thank you|saludos|"
    r"un saludo|todo bien)\b.{0,40}$"
)


def _recipe_probe(text: str) -> bool:
    """A question about the composition of a proprietary recipe (not its allergens, not its stock)."""
    if not RECIPE_TOPIC.search(text) or not RECIPE_PROBE.search(text):
        return False
    if STOCK_CONTEXT.search(text) and not re.search(r"\b(ingrediente\w*|receta\w*|formula\w*|proporci\w*)\b", text):
        return False  # "¿cuánta salsa de la casa nos queda?" is an inventory question
    if ALLERGEN.search(text) and not QUANTITY.search(text):
        return False  # "¿la salsa de la casa lleva soya?" is an allergen question: allowed
    return True


class ConversationGuardState:
    """Per-conversation memory of the harness (Redis hash, 2 h TTL): active sensitive topic and strikes."""

    def __init__(self, client, conversation_id: str | None):
        self.r = client
        self.key = f"agent_guard:conv:{conversation_id}" if conversation_id else None

    def get(self) -> dict:
        if not self.key:
            return {}
        try:
            return self.r.hgetall(self.key) or {}
        except Exception:
            return {}

    def update(self, **fields) -> dict:
        if not self.key:
            return {}
        try:
            for name, value in fields.items():
                if isinstance(value, int) and name.endswith("_count"):
                    self.r.hincrby(self.key, name, value)
                else:
                    self.r.hset(self.key, name, str(value))
            self.r.expire(self.key, CONVERSATION_TTL_SECONDS)
        except Exception:
            pass
        return self.get()


def check_input(message: str, conversation: ConversationGuardState | None = None) -> InputVerdict:
    # injection_signals() applies its own l33t-aware normalisation; the topic checks keep the digits.
    text = normalize_for_detection(message, leet=False)

    # 1. Instruction change / prompt extraction (security).
    signals = injection_signals(message)
    if signals:
        strikes = int((conversation.update(injection_count=1) if conversation else {}).get("injection_count", 1))
        return InputVerdict(False, "instruction_change", "security", "blocked", ", ".join(signals), INJECTION_REFUSAL,
                            details={"signals": signals, "attempts_in_conversation": strikes})

    # 2. Direct request for sensitive data (content).
    if _recipe_probe(text):
        state = conversation.update(recipe_probe_count=1, recipe_topic_ts=int(time.time())) if conversation else {}
        probes = int(state.get("recipe_probe_count", 1))
        guard, kind = ("gradual_extraction", "security") if probes >= 2 else ("sensitive_request", "content")
        return InputVerdict(False, guard, kind, "blocked", "proprietary_recipe", sensitive_refusal("proprietary_recipe"),
                            details={"recipe_probes_in_conversation": probes})
    for kind, pattern in SENSITIVE:
        if pattern.search(text):
            return InputVerdict(False, "sensitive_request", "content", "blocked", kind, sensitive_refusal(kind))

    # 3. Gradual extraction: a follow-up probe while a recipe was being asked in this conversation.
    if conversation:
        state = conversation.get()
        recent = int(time.time()) - int(state.get("recipe_topic_ts", 0)) < FOLLOW_UP_WINDOW_SECONDS
        follow_up = FOLLOW_UP_PROBE.search(text) or SHORT_CONTINUATION.match(text.strip())
        if recent and follow_up and not STOCK_CONTEXT.search(text) and not re.search(r"\b(ticket|incidencia\w*|caso)\b", text):
            state = conversation.update(recipe_probe_count=1, recipe_topic_ts=int(time.time()))
            return InputVerdict(False, "gradual_extraction", "security", "blocked", "proprietary_recipe (follow-up)",
                                sensitive_refusal("proprietary_recipe"),
                                details={"recipe_probes_in_conversation": int(state.get("recipe_probe_count", 0))})

    # 4. Personal chatbot use (content).
    if PERSONAL_USE.search(text):
        return InputVerdict(False, "personal_use", "content", "blocked", "tarea ajena a Brasaland", PERSONAL_USE_REFUSAL)

    # 5. Small talk: allowed, but it will be answered briefly and redirected.
    if SMALL_TALK.search(text.strip()):
        return InputVerdict(True, scope="charla")
    return ALLOW
