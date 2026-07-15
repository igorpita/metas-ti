#!/bin/bash
# Script para build, tag e push da imagem Docker

set -e

# Configurações
REGISTRY="${1:-seu-usuario}"  # Docker Hub user ou URL do registry privado
VERSION="${2:-v1.0}"
IMAGE_NAME="metas-ti"

echo "🏗️  Building Docker image..."
docker build -t $REGISTRY/$IMAGE_NAME:$VERSION .
docker tag $REGISTRY/$IMAGE_NAME:$VERSION $REGISTRY/$IMAGE_NAME:latest

echo "✅ Image built successfully:"
echo "   $REGISTRY/$IMAGE_NAME:$VERSION"
echo "   $REGISTRY/$IMAGE_NAME:latest"

read -p "Push to registry? (y/n) " -n 1 -r
echo
if [[ $REPLY =~ ^[Yy]$ ]]; then
    echo "🚀 Pushing to registry..."
    docker login
    docker push $REGISTRY/$IMAGE_NAME:$VERSION
    docker push $REGISTRY/$IMAGE_NAME:latest
    echo "✅ Push complete!"
fi
