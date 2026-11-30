"""Catálogo de EXEMPLO para a ferramenta de retrato (e só para ela): num banco de teste novo, sem nenhum equipamento, a semente precisa de alguns itens dos dois
jeitos de cobrar (por peça e dia, e por período). Os nomes e preços são inventados; o sistema em si nasce com o catálogo vazio (cada empresa cadastra o seu, ou
importa pela tela Configurações → Importar planilha)."""
from app.database import db_session

# (nome, categoria, tipo_precificacao, unidade, diária, semana, quinzena, mês)
EQUIPAMENTOS = [
    ("Cavaletes", "Estruturas", "por_peca_dia", "peça", 5.50, 2.00, 1.00, 0.62),
    ("Plataformas Metálicas", "Estruturas", "por_peca_dia", "peça", 4.00, 2.60, 1.70, 1.05),
    ("Rodízios Giratórios", "Estruturas", "por_peca_dia", "peça", 3.20, 1.40, 0.80, 0.50),
    ("Sapatas Ajustáveis", "Estruturas", "por_peca_dia", "peça", 2.40, 1.10, 0.60, 0.35),
    ("Escoras Metálicas", "Estruturas", "pacote_periodo", "peça", 6.00, 15.00, 19.00, 23.00),
    ("Roçadeira", "Jardinagem", "pacote_periodo", "unidade", 130.00, 270.00, 340.00, 430.00),
    ("Compactador de Solo", "Obras", "pacote_periodo", "unidade", 210.00, 640.00, 900.00, 1300.00),
    ("Compressor de Ar", "Ferramentas", "pacote_periodo", "unidade", 120.00, 230.00, 290.00, 370.00),
    ("Gerador Elétrico 3000W", "Energia", "pacote_periodo", "unidade", 115.00, 330.00, 450.00, 590.00),
    ("Transformador", "Energia", "pacote_periodo", "unidade", 45.00, 110.00, 150.00, 190.00),
]
# (nome, categoria, preço de venda): acessórios vendidos junto com a locação
VENDA = [
    ("Disco de Corte", "Acessórios", 29.00),
    ("Lâmina de Reposição", "Acessórios", 59.00),
]


def seed():
    """Põe o catálogo de exemplo num banco SEM equipamentos (num banco que já tem algum, não faz nada)."""
    with db_session() as conn:
        if conn.execute("SELECT 1 FROM equipamentos LIMIT 1").fetchone():
            return
        for nome, categoria, tipo, unidade, diaria, semana, quinzena, mes in EQUIPAMENTOS:
            conn.execute("""INSERT INTO equipamentos (nome, categoria, tipo_negocio, tipo_precificacao, unidade, preco_diaria, preco_semana, preco_quinzena, preco_mes)
                            VALUES (?, ?, 'locacao', ?, ?, ?, ?, ?, ?)""", (nome, categoria, tipo, unidade, diaria, semana, quinzena, mes))
        for nome, categoria, preco in VENDA:
            conn.execute("INSERT INTO equipamentos (nome, categoria, tipo_negocio, unidade, preco_venda) VALUES (?, ?, 'venda', 'unidade', ?)", (nome, categoria, preco))
