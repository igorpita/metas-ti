# Metas TI

Sistema para definir as metas da equipe, lançar os resultados todo mês, gerar o book de cada colaborador e montar um ranking justo entre equipes diferentes.

## Rotina de uso

| Quando | Onde | O quê |
|---|---|---|
| Início do ano | **Metas do ano** | Para cada equipe: escolher indicadores, alvo e peso de cada pessoa. Dá para aplicar o mesmo indicador a todos de uma vez ou copiar as metas do ano anterior. |
| Todo mês | **Lançar resultados** | Uma grade por equipe e mês. Enter desce para a linha seguinte, e dá para colar uma coluna do Excel. A nota aparece enquanto você digita. O painel mostra o que está pendente. |
| Quando quiser | **Painel / Ranking** | Visão por equipe, top 5, metas abaixo do esperado e ranking geral ou por equipe, por mês, trimestre, semestre ou ano. |
| Fechamento | **Books individuais** | Uma página por colaborador, com KPIs, metas mês a mês e gráficos. Use "Imprimir / salvar em PDF" para gerar o arquivo e compartilhar. |

## Apuração pelo GLPI

A página **Apuração GLPI** lê os chamados direto do banco MySQL do GLPI (somente leitura) e calcula, para cada pessoa, equipe e mês:

| Métrica | Regra |
|---|---|
| Chamados solucionados | chamados com solução no mês. O crédito vai para **quem registrou a solução**. Se o chamado foi encerrado sem solução registrada, vai para o técnico atribuído, quando ele é único. A equipe soma os seus membros. |
| Incidentes solucionados | o mesmo, só para o tipo Incidente |
| SLA de solução cumprido (%) | entre os solucionados com prazo definido, quantos foram resolvidos até o prazo |
| Tempo médio de solução (h) | tempo de solução calculado pelo GLPI, que considera o calendário |
| Backlog vencido (%) | em aberto no fim do mês e já fora do prazo, pela atribuição atual do chamado |
| Chamados indevidos (%) | entre os chamados solucionados no mês (pela pessoa ou pela equipe), quantos estão em categoria "0 - Chamado Indevido". Menor é melhor |
| Resolvidos pela equipe (% do total) | só para a equipe: dos chamados solucionados no mês (por qualquer técnico), quantos tiveram a solução registrada por um membro da equipe. Para o N1 Service Desk, é a taxa de resolução no 1º nível |

Só entram chamados da **entidade 0** (a da TI); as demais entidades são de outras áreas. Para mudar, use `GLPI_ENTIDADES`. Chamados em categorias "0 - Chamado Indevido" ficam fora de todas as métricas, exceto da taxa de indevidos, e aparecem contados à parte.

- **Conferir:** todo número é um link para a lista de chamados que o compõem, e cada chamado tem link para o GLPI.
- **Lançar:** indicadores com "Fonte = GLPI" (cadastro de Indicadores) aparecem com o valor apurado ao lado do valor lançado. Basta marcar e aplicar.
- **Vincular:** em *Apuração GLPI → Vínculos com o GLPI*, associe cada pessoa ao seu usuário no GLPI (o sistema sugere pelo nome) e cada equipe aos seus grupos.
- **Configurar:** variáveis `GLPI_DB_*` e `GLPI_URL` em [.env.example](.env.example). Para testar a conexão: `flask --app wsgi glpi testar`.

As regras estão em [gestao/glpi/apuracao.py](gestao/glpi/apuracao.py) e os testes em [tests/test_glpi.py](tests/test_glpi.py).

## Como a nota é calculada (ranking justo)

1. **Nota do mês** de cada meta = % de atingimento do alvo, de 0 a 110:
   - "maior é melhor": `realizado ÷ alvo × 100`
   - "menor é melhor": `alvo ÷ realizado × 100`
2. **Nota da meta no período** = média das notas dos meses com resultado lançado.
3. **Nota da pessoa** = média das notas das metas, **ponderada pelo peso**.
4. **Cobertura** = parte do peso que já tem resultado. Só entra no ranking quem tem cobertura ≥ 50%.

Todos são medidos pelo % de atingimento das *próprias* metas, então pessoas de equipes diferentes ficam na mesma escala. Metas **coletivas** (da equipe) aparecem no painel e no book, mas não entram na nota individual. A **tolerância** de cada indicador só define a cor (atenção × abaixo) e não altera a nota.

As regras estão em [gestao/calculo.py](gestao/calculo.py), com testes em [tests/test_calculo.py](tests/test_calculo.py).

## Estrutura

```
gestao/
  models.py        Equipe, Pessoa, Indicador, Meta (alvo+peso por ano), Resultado (realizado por mês), Usuario
  calculo.py       regras de nota, período e ranking (funções puras)
  servicos.py      consultas ao banco + aplicação das regras
  seguranca.py     login, CSRF, perfis (admin / gestor / somente leitura)
  glpi/            apuracao.py (métricas, puras) + fonte.py (leitura do MySQL do GLPI)
  views/           painel+ranking+book, lançamentos, metas, cadastros, apuração GLPI, usuários+backup/restauração
  templates/       HTML renderizado no servidor (Jinja)
  static/          app.css, lancamentos.js
scripts/migrar_v1.py   migração única do banco da versão 1
tests/             pytest
wsgi.py            ponto de entrada
```

## Rodar localmente

```bash
python -m venv .venv
.venv\Scripts\activate            # Linux/Mac: source .venv/bin/activate
pip install -r requirements-dev.txt
python wsgi.py                    # http://127.0.0.1:5000
pytest                            # testes
```

No primeiro start com banco vazio, o usuário `admin` é criado com a senha de `ADMIN_PASSWORD` ou com uma senha aleatória mostrada no terminal. Variáveis disponíveis: [.env.example](.env.example).

Esqueceu a senha? `flask --app wsgi definir-senha admin` (no Docker: `docker exec -it <container> flask --app wsgi definir-senha admin`).

## Docker

```bash
docker compose up --build                         # desenvolvimento
```

Produção (Swarm / Portainer): cada push no `main` publica a imagem `ghcr.io/igorpita/metas-ti` pelo GitHub Actions, e a stack usa [docker-compose.prod.yml](docker-compose.prod.yml). Passo a passo em [DEPLOY_PORTAINER.md](DEPLOY_PORTAINER.md).

SQLite exige **uma réplica só**. Backup e restauração: menu *Usuários* (admin).

- **Baixar backup do banco** gera uma cópia completa (`.db`).
- **Restaurar** substitui todo o banco pelo arquivo enviado, inclusive usuários e senhas, e encerra a sessão. O banco anterior fica guardado em `data/backups/` (as 5 cópias mais recentes).
- Serve também para levar ao servidor um banco preparado em outra máquina, por exemplo o `gestao_metas.db` gerado localmente pela migração da versão 1.

## Migração da versão 1

A versão 1 usava `data/metas.db`. A versão 2 usa `data/gestao_metas.db` e nunca altera o banco antigo.

```bash
python -m scripts.migrar_v1                      # local
docker exec -it <container> python -m scripts.migrar_v1 \
  --origem /app/data/metas.db --destino /app/data/gestao_metas.db --substituir   # no servidor
```

No servidor o primeiro start já cria um banco vazio, daí o `--substituir`; reinicie o serviço depois de migrar.

- A junção dos cadastros duplicados segue [scripts/mapa_pessoas_v1.json](scripts/mapa_pessoas_v1.json). Confira se os ids batem com o banco do servidor antes de rodar lá.
- Uma cópia do v1, a matriz de competências exportada em CSV e o relatório ficam em `data/legado/`.
- Os usuários são mantidos com as mesmas senhas (o perfil `visualizador` passa a se chamar `leitor`).
- Depois de migrar, revise as metas listadas no relatório como "usando alvo padrão" e ajuste os pesos.
- A imagem nova roda como usuário sem privilégios (uid 1000). Se o volume antigo foi criado como root e a escrita falhar, rode uma vez `chown -R 1000:1000` na pasta do volume.
