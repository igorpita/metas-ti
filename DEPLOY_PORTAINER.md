# Deploy no Docker Swarm com Portainer

A imagem é construída pelo GitHub Actions e publicada no GHCR. O Swarm só baixa a imagem; não é preciso Docker na máquina de desenvolvimento nem build no servidor.

```
push no main ──> GitHub Actions (testes + build) ──> ghcr.io/igorpita/metas-ti:latest ──> stack "metas" no Portainer
```

Arquivos envolvidos: [.github/workflows/docker.yml](.github/workflows/docker.yml), [Dockerfile](Dockerfile), [docker-compose.prod.yml](docker-compose.prod.yml).

## 1. Publicar a imagem

Todo push no `main` roda os testes e publica duas tags: `latest` e `sha-<commit>`. Uma tag git `v*` (ex.: `git tag v2.0 && git push origin v2.0`) publica a tag de mesmo nome.

Acompanhe em **GitHub → Actions → Imagem Docker**. A imagem aparece em **GitHub → perfil → Packages → metas-ti**.

## 2. Acesso do Swarm à imagem

O repositório é público e a imagem também: o Swarm baixa sem credencial, não há nada a configurar. A imagem não contém banco nem `.env`, mas contém o código e [scripts/mapa_pessoas_v1.json](scripts/mapa_pessoas_v1.json) (nomes da equipe), que já estão públicos no repositório.

Se um dia o pacote passar a privado (GitHub → Packages → metas-ti → *Package settings*): crie um *Personal access token (classic)* só com o escopo `read:packages` e, no Portainer, **Registries → Add registry → Custom registry**, URL `ghcr.io`, com o usuário do GitHub e o token como senha.

## 3. Antes de trocar a versão 1: backup

No nó onde a stack roda:

```bash
docker run --rm -v metas_metas_db:/data -v "$PWD":/bkp alpine \
  tar czf /bkp/metas_v1_$(date +%Y%m%d).tgz -C /data .
```

Confirme o nome do volume com `docker volume ls | grep metas`. Se a stack não se chama `metas`, o volume tem outro prefixo: ajuste aqui e mantenha o mesmo nome de stack no passo 4, senão a versão 2 sobe com volume vazio.

A versão 1 rodava como root; a versão 2 roda como uid 1000. Ajuste o dono dos arquivos do volume:

```bash
docker run --rm -v metas_metas_db:/data alpine chown -R 1000:1000 /data
```

## 4. Atualizar a stack

No Portainer: **Stacks → metas → Editor**. Substitua o conteúdo pelo de [docker-compose.prod.yml](docker-compose.prod.yml) e preencha em **Environment variables**:

| Variável | Valor |
|---|---|
| `GLPI_DB_HOST`, `GLPI_DB_USER`, `GLPI_DB_PASSWORD` | acesso somente leitura ao MySQL do GLPI |
| `GLPI_DB_NAME`, `GLPI_DB_PORT` | só se diferentes de `glpi` e `3306` |
| `GLPI_URL` | endereço do GLPI, para os links dos chamados |
| `TRAEFIK_NETWORK` | nome da rede overlay do Traefik, se não for `network_public` (confira em **Networks** ou na stack de outro serviço publicado por ele) |
| `METAS_TAG` | opcional: fixa uma versão (ex.: `sha-abc1234`); padrão `latest` |
| `ADMIN_PASSWORD` | opcional: só vale com banco vazio (não é o caso na migração) |

Clique em **Update the stack** com *Re-pull image* ligado.

Pela linha de comando, no manager: `docker stack deploy --with-registry-auth -c docker-compose.prod.yml metas`.

O nó do Swarm precisa alcançar o MySQL do GLPI na porta 3306.

O acesso é pelo Traefik, em `https://metas.vps.oab-ba.org.br` (labels em `deploy.labels` do compose, certificado pelo `letsencryptresolver`). A porta 5000 deixou de ser publicada no nó, e o cookie de sessão só trafega por HTTPS.

## 5. Migrar os dados da versão 1

Com o serviço no ar, o log mostra o aviso de que há um `metas.db` da versão 1. O primeiro start já cria um `gestao_metas.db` vazio, por isso a migração usa `--substituir`.

1. Confira se os ids em [scripts/mapa_pessoas_v1.json](scripts/mapa_pessoas_v1.json) batem com o banco do servidor (o mapa foi montado a partir de uma cópia local).
2. No Portainer, abra **Containers → metas_metas-ti… → Console** (usuário `app`) e rode:

   ```bash
   python -m scripts.migrar_v1 --origem /app/data/metas.db --destino /app/data/gestao_metas.db --substituir
   ```

3. Reinicie o serviço para ele abrir o banco novo: **Services → metas_metas-ti → Update → Force update** (ou `docker service update --force metas_metas-ti`).
4. Entre com um usuário da versão 1 (as senhas são as mesmas) e revise o relatório em `/app/data/legado/relatorio_migracao.txt`: metas "usando alvo padrão" e pesos.

O `metas.db` antigo nunca é alterado; uma cópia fica em `/app/data/legado/`.

## 6. Conferir

```bash
docker service ps metas_metas-ti --no-trunc    # deve estar Running
docker service logs metas_metas-ti --tail 50   # "Modo PRODUÇÃO (Gunicorn, 2 workers)"
```

Abra `https://metas.vps.oab-ba.org.br`. Para testar o GLPI, no console do container: `flask --app wsgi glpi testar`.

## Atualizações seguintes

Push no `main`, espere o Actions terminar e, no Portainer, **Stacks → metas → Update the stack** com *Re-pull image* ligado. Para voltar atrás, defina `METAS_TAG` com o `sha-…` anterior e atualize a stack.

## Problemas comuns

| Sintoma | Causa provável |
|---|---|
| Tarefa rejeitada, "No such image" | nó sem acesso a `ghcr.io`, tag inexistente em `METAS_TAG` ou pacote tornado privado sem credencial |
| Container reinicia com erro de permissão em `/app/data` | faltou o `chown` do passo 3 |
| "O destino já existe" na migração | faltou `--substituir` |
| Dados antigos continuam aparecendo após migrar | faltou reiniciar o serviço (passo 5.3) |
| Deploy falha com "network … not found" | `TRAEFIK_NETWORK` não é o nome da rede do Traefik |
| 404 ou "Gateway Timeout" no endereço | serviço fora da rede do Traefik, ou DNS de `metas.vps.oab-ba.org.br` não aponta para o Swarm |
| Tarefa em *Pending* | veja [TROUBLESHOOTING.md](TROUBLESHOOTING.md) |

Não aumente as réplicas: o banco é SQLite em volume local, só funciona com **uma réplica** e sempre no mesmo nó.
