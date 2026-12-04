"""Regras puras: validação, cores e a grade do calendário."""
import calendar
import datetime
import re
import zoneinfo

STATUS = {"pendente": "Pendente", "andamento": "Em andamento", "concluida": "Concluída"}


class ErroValidacao(ValueError):
    """Dado recusado; a mensagem é mostrada ao usuário."""


def texto(valor, campo, maximo, obrigatorio=False):
    valor = (valor or "").strip()
    if obrigatorio and not valor:
        raise ErroValidacao(f"Preencha o campo {campo}.")
    if len(valor) > maximo:
        raise ErroValidacao(f"O campo {campo} aceita até {maximo} caracteres.")
    return valor


def validar_cor(cor):
    cor = (cor or "").strip()
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", cor):
        raise ErroValidacao("Cor inválida. Use o formato #RRGGBB.")
    return cor.upper()


def validar_data(valor):
    """Devolve a data em AAAA-MM-DD, ou None quando vazia."""
    valor = (valor or "").strip()
    if not valor:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", valor):
        try:
            data = datetime.date.fromisoformat(valor)
        except ValueError:
            pass
        else:
            if 2000 <= data.year <= 2100:
                return valor
    raise ErroValidacao("Data inválida.")


PERFIS = ("gestor", "vendedor")

try:
    FUSO = zoneinfo.ZoneInfo("America/Sao_Paulo")
except zoneinfo.ZoneInfoNotFoundError:  # sem banco de fusos instalado
    FUSO = datetime.timezone(datetime.timedelta(hours=-3))  # o Brasil não tem horário de verão

CONFIG_PADRAO = {"expediente_inicio": "09:00", "expediente_fim": "18:00",
                 "dias_uteis": "1,2,3,4,5", "duracao_padrao": "60"}


def agora_local():
    """Hora de Brasília, sem informação de fuso."""
    return datetime.datetime.now(FUSO).replace(tzinfo=None)


def validar_hora(valor):
    """Devolve HH:MM (minutos 00, 15, 30 ou 45), ou None quando vazia."""
    valor = (valor or "").strip()
    if not valor:
        return None
    if re.fullmatch(r"([01]\d|2[0-3]):(00|15|30|45)", valor):
        return valor
    raise ErroValidacao("Horário inválido. Use intervalos de 15 minutos.")


def validar_duracao(valor):
    try:
        minutos = int(valor)
    except (TypeError, ValueError):
        raise ErroValidacao("Duração inválida.") from None
    if not 15 <= minutos <= 480 or minutos % 15:
        raise ErroValidacao("A duração deve ser de 15 a 480 minutos, de 15 em 15.")
    return minutos


def intervalo(data, hora, duracao_min):
    """(início, fim) como datas locais, ou None quando a atividade não tem hora."""
    if not data or not hora:
        return None
    inicio = datetime.datetime.strptime(f"{data} {hora}", "%Y-%m-%d %H:%M")
    return inicio, inicio + datetime.timedelta(minutes=duracao_min)


def validar_config(valores):
    limpo = {}
    for chave, valor in valores.items():
        if chave not in CONFIG_PADRAO:
            raise ErroValidacao("Configuração desconhecida.")
        if chave in ("expediente_inicio", "expediente_fim"):
            valor = validar_hora(valor)
            if valor is None:
                raise ErroValidacao("Informe o horário de início e de fim do expediente.")
        elif chave == "duracao_padrao":
            valor = str(validar_duracao(valor))
        else:
            dias = sorted({d for d in str(valor).split(",") if d})
            if not dias or any(d not in "1234567" or len(d) != 1 for d in dias):
                raise ErroValidacao("Escolha pelo menos um dia útil.")
            valor = ",".join(dias)
        limpo[chave] = valor
    if limpo["expediente_inicio"] >= limpo["expediente_fim"]:
        raise ErroValidacao("O expediente precisa terminar depois de começar.")
    return limpo


def dentro_do_expediente(inicio, fim, config):
    if inicio.date() != fim.date():
        return False
    if str(inicio.isoweekday()) not in config["dias_uteis"].split(","):
        return False
    return (config["expediente_inicio"] <= inicio.strftime("%H:%M")
            and fim.strftime("%H:%M") <= config["expediente_fim"])


def validar_email(valor):
    valor = (valor or "").strip().lower()
    if len(valor) > 120 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", valor):
        raise ErroValidacao("E-mail inválido.")
    return valor


def validar_senha(valor):
    if not isinstance(valor, str) or not 8 <= len(valor) <= 200:
        raise ErroValidacao("A senha precisa ter de 8 a 200 caracteres.")
    return valor


def validar_perfil(valor):
    if valor not in PERFIS:
        raise ErroValidacao("Perfil inválido.")
    return valor


def cor_do_texto(fundo):
    """Preto ou branco, o que tiver mais contraste sobre o fundo (WCAG)."""
    def canal(i):
        c = int(fundo[i:i + 2], 16) / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    luz = 0.2126 * canal(1) + 0.7152 * canal(3) + 0.0722 * canal(5)
    return "#000000" if (luz + 0.05) / 0.05 >= 1.05 / (luz + 0.05) else "#ffffff"


def semanas_do_mes(ano, mes):
    """Semanas completas (domingo a sábado) que cobrem o mês."""
    return calendar.Calendar(firstweekday=6).monthdatescalendar(ano, mes)
