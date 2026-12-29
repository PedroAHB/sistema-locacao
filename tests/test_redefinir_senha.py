"""Testes: o script offline "Redefinir Senha.bat" (tools/redefinir_senha.py) e auth.redefinir_senha — para quem esqueceu a senha de agora.

Banco temporário criado do schema, com senhas SÓ DE TESTE inventadas aqui; as respostas que a pessoa digitaria (usuário, senha nova duas vezes) vêm de funções falsas, e a
tela recebe um coletor de mensagens. Nunca toca o banco real.

- escolhe o usuário pelo número ou pelo nome (sem diferenciar maiúscula); nome que não existe não altera nada;
- a senha nova passa pelas mesmas regras da tela Minha conta, pede duas vezes e dá 3 chances;
- grava só o hash, encerra TODAS as sessões da conta (e só dela) e anota na tela Atividade;
- recusa em vez de criar um banco vazio quando o banco não existe; não cria usuário; conta desativada continua desativada;
- Ctrl+C / janela sem teclado cancelam sem alterar nada;
- o "Redefinir Senha.bat" usa o .venv e chama o script.

Rodar com:
    python -m unittest tests.test_redefinir_senha
"""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.auth as auth
import app.database as database
from app.utils import ler_atividade_recente
from tools import redefinir_senha as script

RAIZ = Path(__file__).resolve().parent.parent
SENHA_ADMIN = "senha-so-de-teste-1"
SENHA_OPERADOR = "senha-so-de-teste-2"
NOVA = "senha-nova-inventada-7"


class _Falas:
    """O que a pessoa digitaria, na ordem; o que o script mostra fica em `.tela`."""

    def __init__(self, respostas=(), senhas=()):
        self.respostas, self.senhas, self.tela = list(respostas), list(senhas), []

    def entrada(self, pergunta):
        self.tela.append(pergunta)
        if not self.respostas:
            raise EOFError
        return self.respostas.pop(0)

    def ler_senha(self, pergunta):
        self.tela.append(pergunta)
        if not self.senhas:
            raise EOFError
        return self.senhas.pop(0)

    def saida(self, texto=""):
        self.tela.append(texto)

    def texto(self):
        return "\n".join(self.tela)


class _Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self._db_antigo, self._dir_antigo = database.DB_PATH, database.DATA_DIR
        database.DATA_DIR = Path(self._tmp.name)
        database.DB_PATH = database.DATA_DIR / "teste.db"
        conn = sqlite3.connect(database.DB_PATH)
        conn.executescript(Path(database.SCHEMA_PATH).read_text(encoding="utf-8"))
        conn.execute("INSERT INTO usuarios (nome_usuario, senha_hash) VALUES ('admin', ?)", (auth.hash_senha(SENHA_ADMIN),))
        conn.execute("INSERT INTO usuarios (nome_usuario, senha_hash) VALUES ('operador', ?)", (auth.hash_senha(SENHA_OPERADOR),))
        conn.commit()
        conn.close()

    def tearDown(self):
        database.DB_PATH, database.DATA_DIR = self._db_antigo, self._dir_antigo
        self._tmp.cleanup()

    def _sql(self, sql, *params):
        conn = sqlite3.connect(database.DB_PATH)
        try:
            linhas = conn.execute(sql, params).fetchall()
            conn.commit()
            return linhas
        finally:
            conn.close()

    def _hash(self, usuario):
        return self._sql("SELECT senha_hash FROM usuarios WHERE nome_usuario=?", usuario)[0][0]

    def _rodar(self, falas, argv=()):
        return script.principal(list(argv), falas.entrada, falas.ler_senha, falas.saida)


class TestRedefinir(_Base):
    def test_pelo_numero_da_lista(self):
        falas = _Falas(respostas=["2"], senhas=[NOVA, NOVA])
        self.assertEqual(self._rodar(falas), 0)
        self.assertTrue(auth._confere_hash(NOVA, self._hash("operador")))
        self.assertTrue(auth._confere_hash(SENHA_ADMIN, self._hash("admin")))          # a outra conta fica como estava
        self.assertIn("1) admin", falas.texto())
        self.assertIn("2) operador", falas.texto())
        self.assertIn("Pronto. A senha de operador foi trocada", falas.texto())

    def test_pelo_nome_sem_diferenciar_maiuscula_e_pela_opcao(self):
        falas = _Falas(respostas=["  aDMIN "], senhas=[NOVA, NOVA])
        self.assertEqual(self._rodar(falas), 0)
        self.assertTrue(auth._confere_hash(NOVA, self._hash("admin")))
        falas = _Falas(senhas=[NOVA + "x", NOVA + "x"])
        self.assertEqual(self._rodar(falas, ["--usuario", "operador"]), 0)             # com --usuario não pergunta qual
        self.assertTrue(auth._confere_hash(NOVA + "x", self._hash("operador")))
        self.assertNotIn("Qual usuário", falas.texto())

    def test_o_login_aceita_a_senha_nova_e_recusa_a_antiga(self):
        self._rodar(_Falas(respostas=["1"], senhas=[NOVA, NOVA]))
        auth._TENTATIVAS_FALHAS.clear()
        self.addCleanup(auth._TENTATIVAS_FALHAS.clear)
        self.assertEqual(auth.autenticar("admin", NOVA)[0], "admin")
        self.assertIsNone(auth.autenticar("admin", SENHA_ADMIN))

    def test_so_o_hash_e_guardado_e_a_senha_nao_aparece_na_tela(self):
        falas = _Falas(respostas=["1"], senhas=[NOVA, NOVA])
        self._rodar(falas)
        self.assertNotIn(NOVA, self._hash("admin"))
        self.assertNotIn(NOVA, falas.texto())
        self.assertNotIn(NOVA, (database.DATA_DIR / "logs" / "atividade.log").read_text(encoding="utf-8"))

    def test_encerra_todas_as_sessoes_da_conta_e_so_dela(self):
        k1, k2, f1 = auth.criar_sessao("admin"), auth.criar_sessao("admin"), auth.criar_sessao("operador")
        falas = _Falas(respostas=["admin"], senhas=[NOVA, NOVA])
        self._rodar(falas)
        self.assertIsNone(auth.usuario_da_sessao(k1))
        self.assertIsNone(auth.usuario_da_sessao(k2))
        self.assertEqual(auth.usuario_da_sessao(f1), "operador")
        self.assertIn("2 acesso(s)", falas.texto())

    def test_conta_desativada_continua_desativada(self):
        self._sql("UPDATE usuarios SET ativo=0 WHERE nome_usuario='admin'")
        falas = _Falas(respostas=["1"], senhas=[NOVA, NOVA])
        self.assertEqual(self._rodar(falas), 0)
        self.assertIn("conta desativada", falas.texto())
        self.assertEqual(self._sql("SELECT ativo FROM usuarios WHERE nome_usuario='admin'")[0][0], 0)

    def test_anota_na_tela_atividade(self):
        auth.criar_sessao("admin")
        self._rodar(_Falas(respostas=["1"], senhas=[NOVA, NOVA]))
        (linha,) = ler_atividade_recente(database.DATA_DIR / "logs" / "atividade.log")
        self.assertIn("Senha de admin redefinida pelo Redefinir Senha.bat", linha["mensagem"])
        self.assertIn("1 sessão(ões)", linha["mensagem"])
        self.assertRegex(linha["data_hora"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")


class TestRecusas(_Base):
    def _nada_mudou(self):
        self.assertTrue(auth._confere_hash(SENHA_ADMIN, self._hash("admin")))
        self.assertTrue(auth._confere_hash(SENHA_OPERADOR, self._hash("operador")))
        self.assertFalse((database.DATA_DIR / "logs" / "atividade.log").exists())

    def test_usuario_que_nao_existe(self):
        for pedido in ("Ninguem", "0", "3", "", "-1"):
            with self.subTest(pedido=pedido):
                falas = _Falas(respostas=[pedido], senhas=[NOVA, NOVA])
                self.assertEqual(self._rodar(falas), 1)
                self.assertIn("Não existe esse usuário", falas.texto())
        self._nada_mudou()

    def test_senha_fora_das_regras_da_tres_chances(self):
        falas = _Falas(respostas=["1"], senhas=["curta", "12345678", "1234567", "outra-valida-9", "outra-valida-9"])
        self.assertEqual(self._rodar(falas), 1)
        texto = falas.texto()
        self.assertIn("pelo menos 8 caracteres", texto)
        self.assertIn("fácil demais", texto)
        self.assertIn("Nada foi alterado", texto)
        self.assertEqual(sum(1 for t in falas.tela if t.startswith("Senha nova")), script.TENTATIVAS_DA_SENHA)
        self._nada_mudou()

    def test_as_duas_digitacoes_precisam_ser_iguais(self):
        falas = _Falas(respostas=["1"], senhas=[NOVA, NOVA + "x", NOVA + "y", NOVA + "z", NOVA, NOVA + "w"])
        self.assertEqual(self._rodar(falas), 1)
        self.assertIn("As duas senhas são diferentes", falas.texto())
        self._nada_mudou()
        falas = _Falas(respostas=["1"], senhas=[NOVA, NOVA + "x", NOVA, NOVA])                # errou uma vez, acertou na segunda
        self.assertEqual(self._rodar(falas), 0)

    def test_nao_aceita_igual_ao_nome_de_usuario(self):
        falas = _Falas(respostas=["operador"], senhas=["operador", "operador", "operador", "operador", "operador", "operador"])
        self.assertEqual(self._rodar(falas), 1)
        self.assertIn("nome de usuário", falas.texto())

    def test_sem_banco_nao_cria_um_vazio(self):
        database.DB_PATH.unlink()
        falas = _Falas(respostas=["1"], senhas=[NOVA, NOVA])
        self.assertEqual(self._rodar(falas), 1)
        self.assertIn("Não encontrei o banco de dados", falas.texto())
        self.assertFalse(database.DB_PATH.exists())

    def test_banco_sem_usuarios_nao_cria_usuario(self):
        self._sql("DELETE FROM usuarios")
        falas = _Falas(respostas=["1"], senhas=[NOVA, NOVA])
        self.assertEqual(self._rodar(falas), 1)
        self.assertIn("não tem nenhum usuário", falas.texto())
        self.assertEqual(self._sql("SELECT COUNT(*) FROM usuarios")[0][0], 0)

    def test_cancelar_nao_altera_nada(self):
        for falas in (_Falas(respostas=["1"], senhas=[]), _Falas(respostas=[], senhas=[])):            # a janela fechou / sem teclado: EOF
            self.assertEqual(self._rodar(falas), 1)
            self.assertIn("Cancelado. Nada foi alterado.", falas.texto())
        self._nada_mudou()

    def test_ctrl_c_cancela(self):
        def apertou_ctrl_c(_):
            raise KeyboardInterrupt
        falas = _Falas(respostas=["1"])
        self.assertEqual(script.principal([], falas.entrada, apertou_ctrl_c, falas.saida), 1)
        self.assertIn("Cancelado", falas.texto())
        self._nada_mudou()


class TestRedefinirNaBiblioteca(_Base):
    def test_conta_que_nao_existe_devolve_none(self):
        self.assertIsNone(auth.redefinir_senha("Fantasma", NOVA))
        self.assertIsNone(auth.redefinir_senha("", NOVA))

    def test_devolve_quantas_sessoes_foram_encerradas(self):
        auth.criar_sessao("admin")
        auth.criar_sessao("admin")
        self.assertEqual(auth.redefinir_senha("admin", NOVA), 2)
        self.assertEqual(auth.redefinir_senha("admin", NOVA + "x"), 0)


class TestArquivoBat(unittest.TestCase):
    def test_usa_o_ambiente_isolado_e_chama_o_script(self):
        texto = (RAIZ / "Ferramentas" / "Redefinir Senha.bat").read_bytes().decode("ascii")                 # ASCII puro: o cmd do Windows não lê acento de .bat
        self.assertIn("\r\n", texto)
        self.assertNotIn("\n", texto.replace("\r\n", ""))
        self.assertIn(r'if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"', texto)
        self.assertIn(r'"%PY%" tools\redefinir_senha.py', texto)
        self.assertIn("pause", texto)                                                       # a janela não fecha antes de a pessoa ler o resultado
        self.assertTrue((RAIZ / "tools" / "redefinir_senha.py").is_file())


if __name__ == "__main__":
    unittest.main()
