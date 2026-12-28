.PHONY: publish build-ListFunction build-CreateFunction build-GetFunction build-ReplaceFunction build-DeleteFunction build-CharactersFunction build-DirectorsFunction build-LiveFunction build-ReadyFunction

publish:
	dotnet restore src/MovieApi/MovieApi.csproj --locked-mode -p:NuGetAudit=true -p:NuGetAuditMode=all -p:NuGetAuditLevel=high '-warnaserror:NU1900;NU1903;NU1904;NU1905'
	dotnet publish src/MovieApi/MovieApi.csproj -c Release --no-restore --no-self-contained -p:UseAppHost=false -o published

build-ListFunction build-CreateFunction build-GetFunction build-ReplaceFunction build-DeleteFunction build-CharactersFunction build-DirectorsFunction build-LiveFunction build-ReadyFunction:
	cp -R published/. "$(ARTIFACTS_DIR)"
