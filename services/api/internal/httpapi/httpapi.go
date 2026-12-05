// Package httpapi — REST API и WebSocket-поток для веб-клиента.
package httpapi

import (
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"net/http/httputil"
	"net/url"
	"strconv"
	"strings"
	"time"

	"nearby/api/internal/quadtree"
	"nearby/api/internal/store"
)

type Server struct {
	Store       *store.Store
	Hub         *Hub
	PipelineURL *url.URL // сервис чата (RAG) на Python
	Log         *slog.Logger
}

func (s *Server) Routes() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /api/health", s.health)
	mux.HandleFunc("GET /api/stats", s.stats)
	mux.HandleFunc("GET /api/events", s.listEvents)
	mux.HandleFunc("GET /api/events/{id}", s.getEvent)
	mux.HandleFunc("GET /api/heatmap", s.heatmap)
	mux.HandleFunc("GET /api/timeline", s.timeline)
	mux.HandleFunc("GET /api/nearby", s.nearby)
	mux.HandleFunc("GET /api/bursts", s.bursts)
	mux.HandleFunc("GET /api/cells/{hash}", s.cell)
	mux.HandleFunc("GET /ws", s.Hub.ServeWS)
	if s.PipelineURL != nil {
		proxy := httputil.NewSingleHostReverseProxy(s.PipelineURL)
		mux.Handle("POST /api/chat", http.StripPrefix("/api", proxy))
	}
	return cors(logRequests(s.Log, mux))
}

func (s *Server) health(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
	defer cancel()
	if err := s.Store.Pool.Ping(ctx); err != nil {
		writeErr(w, http.StatusServiceUnavailable, "database unavailable")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"status": "ok", "ws_clients": s.Hub.Count()})
}

func (s *Server) stats(w http.ResponseWriter, r *http.Request) {
	st, err := s.Store.Stats(r.Context())
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, st)
}

func (s *Server) listEvents(w http.ResponseWriter, r *http.Request) {
	f, err := parseFilter(r)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	ev, err := s.Store.ListEvents(r.Context(), f)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"events": ev, "count": len(ev)})
}

func (s *Server) getEvent(w http.ResponseWriter, r *http.Request) {
	d, err := s.Store.GetEvent(r.Context(), r.PathValue("id"))
	if errors.Is(err, store.ErrNotFound) {
		writeErr(w, http.StatusNotFound, "event not found")
		return
	}
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, d)
}

func (s *Server) heatmap(w http.ResponseWriter, r *http.Request) {
	f, err := parseFilter(r)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	p := intParam(r, "precision", 8)
	cells, err := s.Store.Heatmap(r.Context(), f, p)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"precision": p, "cells": cells})
}

func (s *Server) timeline(w http.ResponseWriter, r *http.Request) {
	f, err := parseFilter(r)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	b, err := s.Store.Timeline(r.Context(), f)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"buckets": b})
}

func (s *Server) nearby(w http.ResponseWriter, r *http.Request) {
	f, err := parseFilter(r)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	lat, err1 := strconv.ParseFloat(r.URL.Query().Get("lat"), 64)
	lon, err2 := strconv.ParseFloat(r.URL.Query().Get("lon"), 64)
	if err1 != nil || err2 != nil {
		writeErr(w, http.StatusBadRequest, "lat and lon are required")
		return
	}
	radius := floatParam(r, "radius", 2000)
	ev, err := s.Store.Nearby(r.Context(), lat, lon, radius, f)
	if errors.Is(err, quadtree.ErrOutside) {
		writeErr(w, http.StatusBadRequest, "point is outside Almaty")
		return
	}
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"events": ev, "count": len(ev)})
}

func (s *Server) bursts(w http.ResponseWriter, r *http.Request) {
	hours := intParam(r, "hours", 24)
	b, err := s.Store.Bursts(r.Context(), time.Now().Add(-time.Duration(hours)*time.Hour))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"bursts": b})
}

// cell — отладочный эндпоинт: границы ячейки и её соседи.
func (s *Server) cell(w http.ResponseWriter, r *http.Request) {
	h := r.PathValue("hash")
	b, err := s.Store.Tree.Decode(h)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	nb, _ := quadtree.Neighbours(h)
	writeJSON(w, http.StatusOK, map[string]any{"cell": h, "bounds": b, "neighbours": nb, "parent": quadtree.Parent(h)})
}

// parseFilter читает общие параметры: from, to (RFC3339), bbox=minLon,minLat,maxLon,maxLat,
// category (через запятую), min_cred, free, q, limit.
func parseFilter(r *http.Request) (store.Filter, error) {
	q := r.URL.Query()
	now := time.Now()
	f := store.Filter{
		From:  now.Add(-6 * time.Hour),
		To:    now.Add(14 * 24 * time.Hour),
		Query: q.Get("q"),
		Limit: intParam(r, "limit", 500),
	}
	var err error
	if v := q.Get("from"); v != "" {
		if f.From, err = time.Parse(time.RFC3339, v); err != nil {
			return f, errors.New("bad 'from', want RFC3339")
		}
	}
	if v := q.Get("to"); v != "" {
		if f.To, err = time.Parse(time.RFC3339, v); err != nil {
			return f, errors.New("bad 'to', want RFC3339")
		}
	}
	if v := q.Get("bbox"); v != "" {
		parts := strings.Split(v, ",")
		if len(parts) != 4 {
			return f, errors.New("bbox must be minLon,minLat,maxLon,maxLat")
		}
		var n [4]float64
		for i, p := range parts {
			if n[i], err = strconv.ParseFloat(strings.TrimSpace(p), 64); err != nil {
				return f, errors.New("bbox must contain numbers")
			}
		}
		f.BBox = &quadtree.Bounds{MinLon: n[0], MinLat: n[1], MaxLon: n[2], MaxLat: n[3]}
	}
	if v := q.Get("category"); v != "" {
		f.Categories = strings.Split(v, ",")
	}
	f.MinCredibility = float32(floatParam(r, "min_cred", 0))
	f.FreeOnly = q.Get("free") == "1" || q.Get("free") == "true"
	return f, nil
}

func intParam(r *http.Request, name string, def int) int {
	if v, err := strconv.Atoi(r.URL.Query().Get(name)); err == nil {
		return v
	}
	return def
}

func floatParam(r *http.Request, name string, def float64) float64 {
	if v, err := strconv.ParseFloat(r.URL.Query().Get(name), 64); err == nil {
		return v
	}
	return def
}

func (s *Server) fail(w http.ResponseWriter, err error) {
	s.Log.Error("request failed", "err", err)
	writeErr(w, http.StatusInternalServerError, "internal error")
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeErr(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}

func cors(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Access-Control-Allow-Origin", "*")
		w.Header().Set("Access-Control-Allow-Headers", "Content-Type")
		w.Header().Set("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
		if r.Method == http.MethodOptions {
			w.WriteHeader(http.StatusNoContent)
			return
		}
		next.ServeHTTP(w, r)
	})
}

func logRequests(log *slog.Logger, next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		next.ServeHTTP(w, r)
		if r.URL.Path != "/ws" {
			log.Debug("http", "method", r.Method, "path", r.URL.Path, "dur", time.Since(start))
		}
	})
}
