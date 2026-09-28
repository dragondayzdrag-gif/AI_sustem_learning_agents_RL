FROM mcr.microsoft.com/dotnet/sdk:8.0-bookworm-slim AS build
WORKDIR /src
COPY NuGet.Config ./
COPY Assets/TanksAI/Core/ ./Assets/TanksAI/Core/
COPY Worker/ ./Worker/
RUN dotnet publish Worker/TanksAI.Worker.csproj --configfile NuGet.Config -c Release -o /out

FROM mcr.microsoft.com/dotnet/runtime:8.0-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends libsqlite3-0 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=build /out/ ./
USER app
VOLUME /data
ENTRYPOINT ["dotnet", "TanksAI.Worker.dll"]
