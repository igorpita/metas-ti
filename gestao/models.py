"""Modelo de dados.

Equipe ─< Pessoa
Indicador (catálogo: o que se mede e em que sentido)
Meta      = um Indicador atribuído a uma Pessoa (meta individual) OU a uma Equipe
            (meta coletiva), em um ano, com alvo e peso.
Resultado = o realizado de uma Meta em um mês (e, opcionalmente, um alvo
            diferente só para aquele mês).
"""
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()


class Usuario(db.Model):
    __tablename__ = 'usuarios'

    PAPEIS = {'admin': 'Administrador', 'gestor': 'Gestor', 'leitor': 'Somente leitura'}

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    nome = db.Column(db.String(120), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    papel = db.Column(db.String(20), nullable=False, default='gestor')
    ativo = db.Column(db.Boolean, nullable=False, default=True)

    def definir_senha(self, senha):
        self.password_hash = generate_password_hash(senha)

    def senha_confere(self, senha):
        return check_password_hash(self.password_hash, senha)

    @property
    def pode_editar(self):
        return self.papel in ('admin', 'gestor')

    @property
    def is_admin(self):
        return self.papel == 'admin'


class Equipe(db.Model):
    __tablename__ = 'equipes'

    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(120), nullable=False, unique=True)
    ordem = db.Column(db.Integer, nullable=False, default=0)
    glpi_grupos = db.Column(db.String(200))  # ids de grupos do GLPI, separados por vírgula

    pessoas = db.relationship('Pessoa', back_populates='equipe', order_by='Pessoa.nome')

    @property
    def grupos_glpi(self):
        return frozenset(int(x) for x in (self.glpi_grupos or '').split(',') if x.strip().isdigit())


class Pessoa(db.Model):
    __tablename__ = 'pessoas'

    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(160), nullable=False)
    cargo = db.Column(db.String(120))
    equipe_id = db.Column(db.Integer, db.ForeignKey('equipes.id'), nullable=False)
    ativo = db.Column(db.Boolean, nullable=False, default=True)
    glpi_usuario_id = db.Column(db.Integer)  # users_id no GLPI

    equipe = db.relationship('Equipe', back_populates='pessoas')
    metas = db.relationship('Meta', back_populates='pessoa', cascade='all, delete-orphan')


class Indicador(db.Model):
    __tablename__ = 'indicadores'

    SENTIDOS = {'maior': 'Quanto maior, melhor', 'menor': 'Quanto menor, melhor'}

    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(200), nullable=False)
    unidade = db.Column(db.String(20), nullable=False, default='un')
    sentido = db.Column(db.String(10), nullable=False, default='maior')
    # Margem (em pontos de nota) abaixo de 100 que ainda conta como "atenção" e não "abaixo".
    tolerancia = db.Column(db.Float, nullable=False, default=5.0)
    descricao = db.Column(db.Text)
    # Equipe "dona" do indicador: só organiza listas; qualquer equipe pode usá-lo.
    equipe_id = db.Column(db.Integer, db.ForeignKey('equipes.id'))
    ativo = db.Column(db.Boolean, nullable=False, default=True)
    metrica_glpi = db.Column(db.String(30))  # chave de glpi.apuracao.METRICAS, se apurado pelo GLPI

    equipe = db.relationship('Equipe')
    metas = db.relationship('Meta', back_populates='indicador', cascade='all, delete-orphan')


class Meta(db.Model):
    __tablename__ = 'metas'
    __table_args__ = (
        db.CheckConstraint('(pessoa_id IS NULL) <> (equipe_id IS NULL)', name='ck_meta_um_responsavel'),
        db.Index('ix_meta_ano', 'ano'),
    )

    id = db.Column(db.Integer, primary_key=True)
    ano = db.Column(db.Integer, nullable=False)
    indicador_id = db.Column(db.Integer, db.ForeignKey('indicadores.id'), nullable=False)
    pessoa_id = db.Column(db.Integer, db.ForeignKey('pessoas.id'))
    equipe_id = db.Column(db.Integer, db.ForeignKey('equipes.id'))
    alvo = db.Column(db.Float, nullable=False)
    peso = db.Column(db.Float, nullable=False, default=1.0)

    indicador = db.relationship('Indicador', back_populates='metas')
    pessoa = db.relationship('Pessoa', back_populates='metas')
    equipe = db.relationship('Equipe')
    resultados = db.relationship('Resultado', back_populates='meta', cascade='all, delete-orphan')

    @property
    def coletiva(self):
        return self.pessoa_id is None

    @property
    def equipe_responsavel(self):
        return self.equipe if self.coletiva else self.pessoa.equipe

    @property
    def responsavel_nome(self):
        return f'Equipe {self.equipe.nome}' if self.coletiva else self.pessoa.nome


class Resultado(db.Model):
    __tablename__ = 'resultados'
    __table_args__ = (db.UniqueConstraint('meta_id', 'mes', name='uq_resultado_meta_mes'),)

    id = db.Column(db.Integer, primary_key=True)
    meta_id = db.Column(db.Integer, db.ForeignKey('metas.id'), nullable=False)
    mes = db.Column(db.Integer, nullable=False)  # 1..12
    realizado = db.Column(db.Float)
    alvo_mes = db.Column(db.Float)  # sobrescreve Meta.alvo só neste mês

    meta = db.relationship('Meta', back_populates='resultados')
