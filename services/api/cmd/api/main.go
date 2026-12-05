// Ядро API системы Nearby: REST + WebSocket поверх PostgreSQL/PostGIS.
package main

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/redis/go-redis/v9"

	"nearby/api/internal/httpapi"
	"nearby/api/internal/store"
)

func env(key, def string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return def
}

func main() {
	level := slog.LevelInfo
	if os.Getenv("DEBUG") != "" {
		level = slog.LevelDebug
	}
	log := slog.New(slog.NewTextHandler(os.Stdout, &slog.HandlerOptions{Level: level}))

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	dsn := os.Getenv("DATABASE_URL")
	if dsn == "" {
		log.Error("DATABASE_URL is not set (see .env.example)")
		os.Exit(1)
	}
	st, err := store.Open(ctx, dsn)
	if err != nil {
		log.Error("database", "err", err)
		os.Exit(1)
	}
	defer st.Close()

	hub := httpapi.NewHub(log)
	if ru := os.Getenv("REDIS_URL"); ru != "" {
		opt, err := redis.ParseURL(ru)
		if err != nil {
			log.Error("bad REDIS_URL", "err", err)
			os.Exit(1)
		}
		rdb := redis.NewClient(opt)
		defer rdb.Close()
		go hub.Listen(ctx, rdb)
	} else {
		log.Warn("REDIS_URL is not set: live updates over WebSocket are disabled")
	}

	srv := &httpapi.Server{Store: st, Hub: hub, Log: log}
	if pu := os.Getenv("PIPELINE_URL"); pu != "" {
		if srv.PipelineURL, err = url.Parse(pu); err != nil {
			log.Error("bad PIPELINE_URL", "err", err)
			os.Exit(1)
		}
	}

	httpSrv := &http.Server{
		Addr:              env("API_ADDR", ":8080"),
		Handler:           srv.Routes(),
		ReadHeaderTimeout: 10 * time.Second,
	}
	go func() {
		log.Info("api listening", "addr", httpSrv.Addr)
		if err := httpSrv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			log.Error("http", "err", err)
			stop()
		}
	}()

	<-ctx.Done()
	shutdownCtx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	_ = httpSrv.Shutdown(shutdownCtx)
	log.Info("api stopped")
}
