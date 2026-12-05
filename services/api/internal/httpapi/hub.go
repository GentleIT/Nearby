package httpapi

import (
	"context"
	"log/slog"
	"net/http"
	"sync"
	"time"

	"github.com/coder/websocket"
	"github.com/redis/go-redis/v9"
)

// EventsChannel — канал Redis Pub/Sub, в который конвейер публикует
// идентификаторы новых и обновлённых событий.
const EventsChannel = "nearby:events"

// Hub рассылает сообщения из Redis всем подключённым WebSocket-клиентам.
type Hub struct {
	log     *slog.Logger
	mu      sync.Mutex
	clients map[*client]struct{}
}

type client struct {
	send chan []byte
}

func NewHub(log *slog.Logger) *Hub {
	return &Hub{log: log, clients: map[*client]struct{}{}}
}

func (h *Hub) Count() int {
	h.mu.Lock()
	defer h.mu.Unlock()
	return len(h.clients)
}

func (h *Hub) broadcast(msg []byte) {
	h.mu.Lock()
	defer h.mu.Unlock()
	for c := range h.clients {
		select {
		case c.send <- msg:
		default: // медленный клиент: пропускаем сообщение, а не блокируем всех
		}
	}
}

// Listen подписывается на Redis и пересылает сообщения клиентам,
// переподключаясь при обрыве. Блокирует до отмены ctx.
func (h *Hub) Listen(ctx context.Context, rdb *redis.Client) {
	for ctx.Err() == nil {
		sub := rdb.Subscribe(ctx, EventsChannel)
		ch := sub.Channel()
		h.log.Info("subscribed to redis", "channel", EventsChannel)
		for msg := range ch {
			h.broadcast([]byte(msg.Payload))
		}
		_ = sub.Close()
		select {
		case <-ctx.Done():
		case <-time.After(2 * time.Second):
		}
	}
}

func (h *Hub) ServeWS(w http.ResponseWriter, r *http.Request) {
	conn, err := websocket.Accept(w, r, &websocket.AcceptOptions{InsecureSkipVerify: true})
	if err != nil {
		return
	}
	c := &client{send: make(chan []byte, 32)}
	h.mu.Lock()
	h.clients[c] = struct{}{}
	h.mu.Unlock()
	defer func() {
		h.mu.Lock()
		delete(h.clients, c)
		h.mu.Unlock()
		_ = conn.CloseNow()
	}()

	ctx := conn.CloseRead(r.Context()) // клиент только слушает
	ping := time.NewTicker(30 * time.Second)
	defer ping.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case msg := <-c.send:
			wctx, cancel := context.WithTimeout(ctx, 5*time.Second)
			err := conn.Write(wctx, websocket.MessageText, msg)
			cancel()
			if err != nil {
				return
			}
		case <-ping.C:
			pctx, cancel := context.WithTimeout(ctx, 5*time.Second)
			err := conn.Ping(pctx)
			cancel()
			if err != nil {
				return
			}
		}
	}
}
