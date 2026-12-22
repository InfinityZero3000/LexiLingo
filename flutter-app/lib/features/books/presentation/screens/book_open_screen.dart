import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/core/widgets/app_back_button.dart';
import 'package:lexilingo_app/core/widgets/error_widget.dart';

import '../../domain/entities/book_entities.dart';
import '../providers/book_provider.dart';
import 'book_detail_screen.dart';
import 'book_reader_screen.dart';

/// Navigate immediately; metadata restoration runs inside the destination so
/// slow storage never leaves a book tap looking unresponsive.
class BookOpenScreen extends StatefulWidget {
  const BookOpenScreen({
    super.key,
    required this.book,
    this.continueReading = false,
  });

  final Book book;
  final bool continueReading;

  @override
  State<BookOpenScreen> createState() => _BookOpenScreenState();
}

class _BookOpenScreenState extends State<BookOpenScreen> {
  bool _ready = false;
  bool _failed = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _prepare();
    });
  }

  Future<void> _prepare() async {
    setState(() => _failed = false);
    final provider = context.read<BookProvider>();
    await provider.openBook(widget.book);
    if (!mounted) return;
    setState(() {
      _ready =
          provider.currentBook?.id == widget.book.id && !provider.openFailed;
      _failed = !_ready;
    });
  }

  @override
  Widget build(BuildContext context) {
    if (_ready) {
      return widget.continueReading
          ? BookReaderScreen(book: widget.book)
          : BookDetailScreen(book: widget.book);
    }
    return Scaffold(
      appBar: AppBar(
        leading: const AppBackButton(),
        title: Text(
          widget.book.title,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
        ),
      ),
      body: _failed
          ? ErrorDisplayWidget.fromMessage(
              message: 'bookReader.couldNotLoad'.tr(),
              onRetry: _prepare,
            )
          : const Center(child: AppLoader()),
    );
  }
}
