package main

import (
	"context"
	"errors"
	"log/slog"
	"testing"

	"github.com/mojimich2015/cryptoscope/libs/go/kafka"
	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/domain"
)

type fakeConsumer struct {
	messages  []kafka.Message
	fetchErr  error
	committed []kafka.Message
	commitErr error
}

func (f *fakeConsumer) Fetch(context.Context) (kafka.Message, error) {
	if len(f.messages) == 0 {
		return kafka.Message{}, f.fetchErr
	}
	msg := f.messages[0]
	f.messages = f.messages[1:]
	return msg, nil
}

func (f *fakeConsumer) Commit(_ context.Context, msg kafka.Message) error {
	if f.commitErr != nil {
		return f.commitErr
	}
	f.committed = append(f.committed, msg)
	return nil
}

type fakeHandler struct {
	errs    []error
	handled []domain.Message
}

func (f *fakeHandler) Handle(_ context.Context, msg domain.Message) error {
	f.handled = append(f.handled, msg)
	if len(f.errs) == 0 {
		return nil
	}
	err := f.errs[0]
	f.errs = f.errs[1:]
	return err
}

func TestRunCommitsOnlyHandledMessages(t *testing.T) {
	consumer := &fakeConsumer{
		messages: []kafka.Message{{Key: "a", Value: []byte("1")}, {Key: "b", Value: []byte("2")}},
		fetchErr: errors.New("closed"),
	}
	handler := &fakeHandler{errs: []error{errors.New("boom")}}

	err := run(context.Background(), consumer, handler, slog.Default())

	if err == nil || err.Error() != "closed" {
		t.Fatalf("expected the fetch error, got %v", err)
	}
	if len(handler.handled) != 2 {
		t.Fatalf("expected both messages to be attempted, got %d", len(handler.handled))
	}
	if len(consumer.committed) != 1 || consumer.committed[0].Key != "b" {
		t.Fatalf("expected only the handled message to be committed, got %v", consumer.committed)
	}
}

func TestRunReturnsFetchError(t *testing.T) {
	consumer := &fakeConsumer{fetchErr: context.Canceled}

	err := run(context.Background(), consumer, &fakeHandler{}, slog.Default())

	if !errors.Is(err, context.Canceled) {
		t.Fatalf("expected context.Canceled, got %v", err)
	}
}

func TestRunKeepsGoingAfterCommitFailure(t *testing.T) {
	consumer := &fakeConsumer{
		messages:  []kafka.Message{{Key: "a"}},
		fetchErr:  errors.New("closed"),
		commitErr: errors.New("commit failed"),
	}
	handler := &fakeHandler{}

	err := run(context.Background(), consumer, handler, slog.Default())

	if err == nil || err.Error() != "closed" {
		t.Fatalf("a commit failure must not stop the loop; expected the fetch error, got %v", err)
	}
	if len(handler.handled) != 1 {
		t.Fatalf("expected the message to be handled once, got %d", len(handler.handled))
	}
}
