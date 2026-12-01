# SIGAE WEB — Sistema Inteligente de Gerenciamento de Atendimentos de Emergência

Aplicação acadêmica em Python, executada localmente e acessada pelo navegador. Foi feita apenas com a biblioteca padrão do Python; não precisa instalar Flask ou outras dependências.

## Como executar

1. Instale o Python 3.10 ou superior.
2. Extraia a pasta `sigae_web` para um local do computador.
3. Abra o Prompt de Comando/Terminal dentro dessa pasta.
4. Execute:

   ```bash
   python app.py
   ```

5. Abra no navegador: **http://127.0.0.1:8000**
6. Para encerrar, volte ao terminal e pressione `Ctrl+C`.

No Windows, inicie com duplo clique em `iniciar_windows.bat`. Esse arquivo define `SIGAE_HOST=0.0.0.0` para aceitar conexões da rede local.

Para iniciar manualmente no Prompt de Comando:

```cmd
set SIGAE_HOST=0.0.0.0
python app.py
```

## O que a aplicação oferece

- Painel com totais de pacientes por situação e médicos disponíveis/ocupados.
- Cadastro automático de pacientes e classificação de risco de 1 (Emergência) a 5 (Não urgente).
- Reclassificação sem duplicar o registro na fila.
- Fila de prioridade: risco, horário de chegada e ID.
- Cadastro e pesquisa de médicos com registro profissional fictício.
- Chamada automática do paciente prioritário e escolha do médico com menor número de consultas concluídas; desempate por atribuição mais antiga e menor ID.
- Conclusão, cancelamento e desfazimento de chamada.
- Controle de disponibilidade, busca por ID e histórico ordenado pela chegada.
- Persistência local em `sigae_data.json`, criado automaticamente na primeira alteração.

## Persistência e acesso

Os dados são gravados no arquivo `sigae_data.json`, na mesma pasta de `app.py`. Para fazer uma cópia de segurança, encerre o servidor e copie esse arquivo. Não apague esse arquivo enquanto quiser manter os cadastros.

Por padrão, o servidor aceita conexões somente do próprio computador (`127.0.0.1`). Isso atende ao uso no navegador local. Para permitir acesso de outros dispositivos na mesma rede, defina `SIGAE_HOST=0.0.0.0` antes de iniciar e use o endereço IP do computador; faça isso apenas em uma rede confiável. Para acesso público pela internet, é necessário hospedar a aplicação em um servidor e configurar segurança adequada. Esta versão não possui autenticação e não deve ser exposta diretamente à internet.

## Testes automatizados

Na pasta do projeto, execute:

```bash
python -m unittest -v test_sigae.py
```

Os testes verificam prioridade com cadastros fora de ordem cronológica, desempates, reclassificação, equilíbrio entre médicos, indisponibilidade, conclusão, cancelamento, desfazimento, histórico, busca e reconstrução dos índices após carregar os dados.

## Observação acadêmica

O SIGAE WEB é uma simulação exclusivamente acadêmica, com dados fictícios. Não é software clínico e não deve ser utilizado para decisões ou atendimentos reais.
