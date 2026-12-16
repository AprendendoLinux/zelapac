# Ferramentas para montar e assinar os repositórios APT e DNF.
FROM debian:stable-slim
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends apt-utils createrepo-c rpm gnupg >/dev/null
