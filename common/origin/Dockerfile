# Build origin trong container → không cần cài Go trên máy N3.
FROM golang:1.22-alpine AS build
WORKDIR /src
COPY origin.go .
RUN go mod init origin && CGO_ENABLED=0 go build -ldflags="-s -w" -o /origin origin.go

FROM alpine:3.20
RUN apk add --no-cache curl ca-certificates
COPY --from=build /origin /usr/local/bin/origin
EXPOSE 8080
ENTRYPOINT ["/usr/local/bin/origin"]
CMD ["-addr", ":8080", "-payload", "512"]
