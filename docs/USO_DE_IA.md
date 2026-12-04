# Uso de IA

Ferramenta: Claude Code (modelo Claude Opus 5.5), no VS Code.
Registros: docs/ia/claude-code-parte1-2026-12-02_04.md e docs/ia/claude-code-parte2-2026-12-04.txt

## Uso 1
- Data: 02/12/2026
- Etapa da prova: início, antes de começar
- Pergunta (literal): "NA MINHA PROVA TA MESMO FALANDO P VC SO ME AUXILIAR?"
- Resumo da resposta: confirmou que a regra da prova só permite IA como tutor (explicar, revisar em palavras), sem escrever a solução.
- O que aproveitei / descartei: aproveitei a regra; fiz os códigos sozinho e usei a IA só para dúvidas.
- Como validei: li a seção de IA do README.md e o CLAUDE.md do repositório.


## Uso 2
- Data: 03/12/2026
- Etapa da prova: repositório (arquivos de orientação de IA)
- Pergunta (literal): "EU QUE FIZ OS CODIGOS, E ACABEI REMOVENDO SEM QUERER OS BGLH DA IA, PODE ADICIONAR DNV PRFVR?"
- Resumo da resposta: a IA restaurou os 9 arquivos de orientação de IA (AGENTS.md, CLAUDE.md etc.) copiando a versão original do repositório do professor.
- O que aproveitei / descartei: aproveitei a restauração; os arquivos ficaram idênticos ao original.
- Como validei: comparei com o repositório do professor (git diff sem diferenças).

## Uso 3
- Data: 03/12 e 04/12/2026
- Etapa da prova: Parte A (o que faltava)
- Pergunta (literal): "OQ FALTA PRA MINHA PROVA?" / "OQ FALTOU NOS MEUS ARQUIVOS"
- Resumo da resposta: listou o que faltava entregar, sem escrever código.
- O que aproveitei / descartei: usei a lista como checklist; organizei e commitei os arquivos eu mesmo.
- Como validei: rodei os testes no container (43 passando).

## Uso 4
- Data: 04/12/2026
- Etapa da prova: Dockerfile
- Pergunta (literal): "n entendi oq tenho q fazer"
- Resumo da resposta: explicou a diferença entre JRE e JDK e por que o Spark precisa do JDK 17.
- O que aproveitei / descartei: eu troquei a imagem para openjdk-17-jdk-headless.
- Como validei: build da imagem e testes no container.

## Uso 5
- Data: 04/12/2026
- Etapa da prova: testes (pytest travando)
- Pergunta (literal): "parece q ele travou nos pontinhos"
- Resumo da resposta: diagnosticou timeout por falta de memória: 41 containers de outros projetos ocupavam os 4 GB do Docker.
- O que aproveitei / descartei: parei os outros containers.
- Como validei: os testes passaram em 44 s depois disso.

## Uso 6
- Data: 04/12/2026
- Etapa da prova: Parte B, AWS Learner Lab
- Pergunta (literal): "eu tenho esse lab da aws, passa o lynk"
- Resumo da resposta: guiou a configuração das credenciais temporárias, do terraform.tfvars (não versionado) e do terraform apply.
- O que aproveitei / descartei: segui os passos; o Terraform e os scripts são meus.
- Como validei: aws sts get-caller-identity e Apply complete (evidências 01 e 02).

## Uso 7
- Data: 04/12/2026
- Etapa da prova: Parte B, Glue Job
- Pergunta (literal): "oq eu faco ent" (job terminou FAILED com SystemExit: 0)
- Resumo da resposta: explicou que o Glue trata SystemExit como falha mesmo com código 0 e deu um esqueleto com lacuna para o final do script.
- O que aproveitei / descartei: completei a lacuna e escrevi a condição `if "--JOB_NAME" not in sys.argv`.
- Como validei: novo terraform apply e job em SUCCEEDED (evidência 04).

## Uso 8
- Data: 04/12/2026
- Etapa da prova: Parte B, dataset em escala
- Pergunta (literal): (colei a saída com saida=137)
- Resumo da resposta: explicou que 137 é o processo morto por falta de memória e sugeriu gerar o features.parquet direto no Mac com uv, nas mesmas versões do requirements.txt.
- O que aproveitei / descartei: gerei assim e documentei o contorno.
- Como validei: arquivo gerado com saida=0 e upload de 938,7 MiB (evidência 03).

## Uso 9
- Data: 04/12/2026
- Etapa da prova: Parte B, evidências
- Pergunta (literal): "eu quero q vc salve os prints"
- Resumo da resposta: a IA recortou meus screenshots e mascarou o número da conta e o UserId nos prints 01 a 07, sem alterar as saídas.
- O que aproveitei / descartei: usei os prints; o 06 eu mesmo mascarei.
- Como validei: conferi cada print antes do commit.

## Uso 10
- Data: 04/12/2026
- Etapa da prova: nuvem.md e este relatório
- Pergunta (literal): "que numeros" / "oq eu faco nesse arquivo"
- Resumo da resposta: indicou de qual print vinha cada número do nuvem.md e montou o modelo deste relatório; também limpou credenciais e número da conta dos registros em docs/ia/.
- O que aproveitei / descartei: preenchi os números e escrevi as explicações do nuvem.md; revisei os blocos deste relatório.
- Como validei: números conferidos com os prints 04 e 07.

## Reflexão

Gustavo é um cara gente boa demais mas a prova dele é de acabar com o aluno kkkkk